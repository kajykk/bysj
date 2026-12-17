"""GDPR 数据匿名化/删除 Mixin.

实现用户的"被遗忘权"(Article 17 - Right to Erasure).

包含:
- anonymize_user: 完整匿名化流程 (密码验证 / 字段脱敏 / 关系清理 / OperationLog)

设计原则:
- 软删除优先: 用户的 PII 字段被脱敏而非物理删除，以保留审计链
- 匿名化: 用户名/邮箱/手机号/紧急联系人等替换为占位符
- 关键业务数据保留: 风险评估/预警/危机事件保留(用于法律合规与系统安全)
- 完整审计: 每次 GDPR 操作写入 OperationLog
- 二次确认: 删除操作要求用户重新输入密码

依赖主类 GDPRService 提供 `self.db`，以及主模块 gdpr_service 提供的模块级工具:
- `ANON_USERNAME_PREFIX` / `ANON_EMAIL_DOMAIN` / `ANON_PHONE` / `ANON_NAME` /
  `ANON_TEXT`: 匿名化占位符常量
- `_safe_decrypt`: PII 安全解密辅助函数

这些模块级工具通过延迟导入 (方法内 import) 访问, 避免与主模块形成循环导入。

OPT-A7（重构）：原 ``anonymize_user`` 为单个约 352 行的巨型函数，横跨多表、
无法单测、事务边界与失败回滚点不可辨识。现拆分为"编排 + 按实体步骤函数"：
主方法只负责顺序编排与最终审计/返回，每个 ``_step_*`` 方法只处理单一实体的
匿名化并返回受影响行数（或行数子字典）。
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import Request
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.exceptions import ServiceError
from app.core.pii_crypto import mask_pii
from app.core.security import verify_password
from app.models.assessment import (
    DataDraft,
    PhysiologicalRecord,
    StructuredAssessment,
    TextEntry,
)
from app.models.counselor import ConsultationRecord
from app.models.intervention import InterventionPlan, InterventionTask, TaskExecution
from app.models.review import CrisisEvent
from app.models.risk import RiskAssessment, WarningNotification
from app.models.user import (
    EmergencyContact,
    User,
    UserCounselorBinding,
    UserProfile,
)


class AnonymizeMixin:
    """GDPR 数据匿名化/删除相关方法 Mixin。

    包含 `anonymize_user` 方法, 实现 GDPR Article 17 被遗忘权。

    依赖主类 GDPRService 提供 `self.db`。
    """

    # ── 被遗忘权 (Article 17 - Right to Erasure) ─────────────────────

    async def anonymize_user(
        self,
        user_id: int,
        *,
        password_confirm: str | None = None,
        keep_legal_records: bool = True,
        # P2-33 第六批：审计上下文由调用方穿入。本审计行的主体是**被匿名化的
        # 目标用户**（operator_id=user_id），因此 tenant_id 不传时默认取目标
        # 用户自己的租户（user.tenant_id）——归属跟着被记录的人走，而不是跟着
        # 发起删除的管理员走；管理员视角另有一条 API 层 admin.gdpr.delete_user。
        request: Request | None = None,
        tenant_id: int | None = None,
        actor_id: int | None = None,
        actor_role: str | None = None,
    ) -> dict[str, Any]:
        """匿名化用户数据 (软删除).

        流程:
        1. 验证密码（防止 CSRF/误操作）；若 password_confirm=None 表示管理员越权操作，跳过密码校验
        2. 匿名化 User 核心字段 (username/email/phone)
        3. 软删除 UserProfile (设置 status='deleted' 但保留行)
        4. 匿名化 EmergencyContact 与各 PII 自由文本表 (C-Svc-8)
        5. 软删除关联关系 (UserCounselorBinding)
        6. 保留风险评估/危机事件 (用于合规审计)
        7. User.status = 'deleted' (无法登录)
        8. 撤销所有 refresh token session
        9. 写 OperationLog 记录本次删除

        Args:
            user_id: 目标用户 ID
            password_confirm: 用户当前密码（用于二次确认）；None 表示管理员越权路径（ISS-074）
            keep_legal_records: 是否保留合规审计数据（默认 True）
            actor_id / actor_role: 发起删除的主体。管理员越权路径传管理员身份，
                仅用于**拒绝**审计里的"操作者"字段；成功审计保持历史口径
                （operator=被匿名化用户本人）。

        Returns:
            摘要信息 (删除时间, 受影响行数)
        """
        # 延迟导入模块级辅助函数，避免与主模块 gdpr_service.py 形成循环导入
        from app.services.gdpr_service import _safe_decrypt

        user = await self._load_deletable_user(user_id)
        self._ensure_password_confirmed(user, password_confirm)
        # R07：管理员集合不变量必须在任何匿名化/软删除/撤销会话之前判定。
        # 自删与管理员越权删除都经过这里，无法绕过。
        await self._ensure_not_last_active_admin(
            user,
            request=request,
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_role=actor_role,
        )

        original_email = _safe_decrypt(user.email, "email")
        anonymized_at = datetime.now(timezone.utc).replace(tzinfo=None)

        # OPT-A7：编排各步骤；每步只做单一实体的匿名化
        self._step_anonymize_user_core(user, user_id)
        await self._step_soft_delete_profile(user_id)
        contacts_anonymized = await self._step_anonymize_emergency_contacts(user_id)

        pii_text_counts: dict[str, int] = {}
        pii_text_counts.update(await self._step_anonymize_pii_texts(user_id))
        pii_text_counts.update(await self._step_anonymize_intervention_chain(user_id))
        pii_text_counts.update(await self._step_clear_json_payloads(user_id))

        await self._step_unbind_counselor_bindings(user_id, anonymized_at)
        sessions_revoked = await self._step_revoke_sessions(user_id)
        risk_assessments_deleted = await self._step_delete_risk_assessments(
            user_id, keep_legal_records=keep_legal_records
        )

        # 写 OperationLog (合规审计 - 必须保留)
        # P2-33 第六批：改走统一审计 helper。detail 由 dict 传入，helper 内统一
        # json.dumps（含 default=str 容错）；下行值本就行 JSON 安全原语，
        # datetime 显式 isoformat 保持可读格式。
        await record_audit(
            self.db,
            actor_id=user_id,
            actor_role=user.role,
            action="gdpr.account.deleted",
            target_type="user",
            target_id=user_id,
            detail={
                "anonymized_at": anonymized_at.isoformat(),
                "original_email_masked": mask_pii(original_email, keep_last=0),
                "keep_legal_records": keep_legal_records,
                "contacts_anonymized": contacts_anonymized,
                "sessions_revoked": sessions_revoked,
                "risk_assessments_deleted": risk_assessments_deleted,
                # C-Svc-8 修复：记录各 PII 表匿名化行数，便于合规审计追溯
                "pii_text_anonymized": pii_text_counts,
            },
            request=request,
            # 归属语义见方法签名注释：None → 目标用户自己的租户
            tenant_id=tenant_id if tenant_id is not None else user.tenant_id,
        )

        await self.db.commit()

        return {
            "user_id": user_id,
            "anonymized_at": anonymized_at.isoformat(),
            "original_email_masked": mask_pii(original_email, keep_last=0),
            "contacts_anonymized": contacts_anonymized,
            "sessions_revoked": sessions_revoked,
            "risk_assessments_deleted": risk_assessments_deleted,
            # C-Svc-8 修复：返回各 PII 表匿名化行数
            "pii_text_anonymized": pii_text_counts,
            "legal_records_retained": keep_legal_records,
            "warning": "账户已匿名化，无法恢复。PII 已被永久替换。",
        }

    # ── 步骤函数（OPT-A7：由 anonymize_user 编排）──────────────────

    async def _load_deletable_user(self, user_id: int) -> User:
        """加载目标用户，校验存在性与未删除状态。"""
        user = await self.db.get(User, user_id)
        if not user:
            raise ValueError("用户不存在")
        if user.status == "deleted":
            raise ValueError("用户已被删除")
        return user

    def _ensure_password_confirmed(self, user: User, password_confirm: str | None) -> None:
        """二次确认密码；None 表示管理员越权路径（ISS-074），跳过校验。

        注意：``verify_password`` 保持模块级导入 —— tests/test_gdpr_pii.py 通过
        patch("app.services.gdpr_service_anonymize.verify_password") 注入测试替身，
        勿改为方法内延迟导入。
        """
        if password_confirm is not None:
            if not verify_password(password_confirm, user.password_hash):
                raise ValueError("密码错误，无法执行删除操作")

    async def _ensure_not_last_active_admin(
        self,
        user: User,
        *,
        request: Request | None,
        tenant_id: int | None,
        actor_id: int | None,
        actor_role: str | None,
    ) -> None:
        """R07：拒绝删除平台最后一个 active 管理员，并写拒绝审计。

        拒绝时不得留下任何副作用：本方法只执行"加锁 + 计数"，不做匿名化、
        软删除或会话撤销；审计行单独提交（异常会把请求事务回滚，审计必须
        先落库才能被查到）。拒绝审计不含密码/邮箱/手机等敏感值。
        """
        from app.services.account_invariants import (
            ACCOUNT_LAST_ADMIN_CODE,
            ensure_not_last_active_admin,
        )

        try:
            await ensure_not_last_active_admin(self.db, user)
        except ServiceError as exc:
            if exc.code != ACCOUNT_LAST_ADMIN_CODE:
                raise
            await record_audit(
                self.db,
                actor_id=actor_id if actor_id is not None else user.id,
                actor_role=actor_role or user.role,
                action="gdpr.account.delete_rejected",
                target_type="user",
                target_id=user.id,
                detail={
                    "reason": ACCOUNT_LAST_ADMIN_CODE,
                    "result": "rejected",
                    "message": exc.message,
                },
                request=request,
                tenant_id=tenant_id if tenant_id is not None else user.tenant_id,
            )
            await self.db.commit()
            raise

    def _step_anonymize_user_core(self, user: User, user_id: int) -> None:
        """步骤：匿名化 User 核心字段（username/email/email_hash/phone/password/avatar）。"""
        from app.core.pii_crypto import compute_blind_index
        from app.core.security import get_password_hash
        from app.services.gdpr_service import ANON_EMAIL_DOMAIN, ANON_USERNAME_PREFIX

        anon_id = ANON_USERNAME_PREFIX + str(user_id) + "_" + uuid.uuid4().hex[:8]
        user.username = anon_id
        anon_email = anon_id + ANON_EMAIL_DOMAIN
        user.email = anon_email
        # PII 加密：同步更新 email_hash 盲索引
        user.email_hash = compute_blind_index(anon_email, "email")
        user.phone = None
        # L-修复：使用随机密码生成有效 bcrypt 哈希，避免伪造格式导致 verify_password 抛异常
        user.password_hash = get_password_hash(secrets.token_urlsafe(32))
        user.status = "deleted"
        user.avatar_url = None
        # 保留 created_at / last_login_at 以满足合规要求

    async def _step_soft_delete_profile(self, user_id: int) -> None:
        """步骤：匿名化 UserProfile 昵称（保留 gender/age/setting 字段用于统计）。"""
        from app.services.gdpr_service import ANON_NAME

        profile = (
            await self.db.execute(select(UserProfile).where(UserProfile.user_id == user_id))
        ).scalar_one_or_none()
        if profile:
            profile.nickname = ANON_NAME

    async def _step_anonymize_emergency_contacts(self, user_id: int) -> int:
        """步骤：匿名化紧急联系人姓名/电话/关系，返回处理行数。"""
        from app.services.gdpr_service import ANON_NAME, ANON_PHONE

        contacts = (
            (await self.db.execute(select(EmergencyContact).where(EmergencyContact.user_id == user_id))).scalars().all()
        )
        for contact in contacts:
            contact.name = ANON_NAME
            contact.phone = ANON_PHONE
            contact.relationship = ANON_NAME
        return len(contacts)

    async def _step_anonymize_pii_texts(self, user_id: int) -> dict[str, int]:
        """步骤：C-Svc-8 自由文本 PII 表匿名化。

        覆盖 ConsultationRecord / CrisisEvent / WarningNotification / TextEntry，
        返回各表处理行数。
        """
        from app.services.gdpr_service import ANON_TEXT

        counts: dict[str, int] = {}

        # ConsultationRecord（咨询记录：notes/main_topics/client_status/interventions/next_plan）
        consultation_records = (
            (await self.db.execute(select(ConsultationRecord).where(ConsultationRecord.user_id == user_id)))
            .scalars()
            .all()
        )
        for rec in consultation_records:
            rec.main_topics = ANON_TEXT
            rec.client_status = ANON_TEXT
            rec.interventions = ANON_TEXT
            rec.next_plan = ANON_TEXT
            rec.notes = ANON_TEXT
        counts["consultation_records"] = len(consultation_records)

        # CrisisEvent（crisis_keywords 语义是 JSON 数组文本，正常写入见 review_service
        # 的 ``json.dumps(keywords)``）
        # P2-31：匿名化按数据主体 user_id 取数（Article 17 履行），显式豁免。
        crisis_events = (
            (
                await self.db.execute(
                    select(CrisisEvent)
                    .where(CrisisEvent.user_id == user_id)
                    .execution_options(tenant_exempt="data_subject_gdpr")
                )
            )
            .scalars()
            .all()
        )
        for ev in crisis_events:
            # REV-2026-10-20 (S2)：原实现写 ANON_TEXT（"[ANONYMIZED]"），不是合法 JSON。
            # 读取侧 review_service 用 json.loads 解析该列，一行业务数据被写成裸字符串
            # 就让该租户危机事件列表整页 500，且已落库、重启不自愈。
            # 这里写空数组：既保持列语义（JSON 数组），也不残留任何危机关键词
            # （关键词本身属健康数据，应随被遗忘权一并擦除）。
            ev.crisis_keywords = json.dumps([])
            if ev.input_summary is not None:
                ev.input_summary = ANON_TEXT
            if ev.handled_action is not None:
                # handled_action 受 _ALLOWED_CRISIS_ACTIONS 枚举约束；写占位符会让
                # 后续状态流转校验拒绝该行。置空表示"处置动作已擦除"，字段本身可空。
                ev.handled_action = None
        counts["crisis_events"] = len(crisis_events)

        # WarningNotification（trigger_reason NOT NULL，handle_note 可空）
        warnings = (
            (await self.db.execute(select(WarningNotification).where(WarningNotification.user_id == user_id)))
            .scalars()
            .all()
        )
        for w in warnings:
            # trigger_reason 为 NOT NULL，必须用占位符
            w.trigger_reason = ANON_TEXT
            if w.handle_note is not None:
                w.handle_note = ANON_TEXT
        counts["warnings"] = len(warnings)

        # TextEntry（content NOT NULL，是 PII 密度最高的字段）
        text_entries = (await self.db.execute(select(TextEntry).where(TextEntry.user_id == user_id))).scalars().all()
        for te in text_entries:
            # content 为 NOT NULL，必须用占位符
            te.content = ANON_TEXT
            # emotion_tags JSON 清空
            te.emotion_tags = []
        counts["text_entries"] = len(text_entries)

        return counts

    async def _step_anonymize_intervention_chain(self, user_id: int) -> dict[str, int]:
        """步骤：干预链路自由文本匿名化（InterventionTask.description /
        TaskExecution.feedback_note），返回各表处理行数。"""
        from app.services.gdpr_service import ANON_TEXT

        counts: dict[str, int] = {}

        # InterventionTask.description（通过 plan_id 关联 user）
        task_desc_result = (
            (
                await self.db.execute(
                    select(InterventionTask)
                    .join(
                        InterventionPlan,
                        InterventionTask.plan_id == InterventionPlan.id,
                    )
                    .where(InterventionPlan.user_id == user_id)
                )
            )
            .scalars()
            .all()
        )
        for task in task_desc_result:
            if task.description is not None:
                task.description = ANON_TEXT
        counts["intervention_tasks"] = len(task_desc_result)

        # TaskExecution.feedback_note
        task_executions = (
            (await self.db.execute(select(TaskExecution).where(TaskExecution.user_id == user_id))).scalars().all()
        )
        for exe in task_executions:
            if exe.feedback_note is not None:
                exe.feedback_note = ANON_TEXT
        counts["task_executions"] = len(task_executions)

        return counts

    async def _step_clear_json_payloads(self, user_id: int) -> dict[str, int]:
        """步骤：清空结构化 JSON 容器（DataDraft / StructuredAssessment /
        PhysiologicalRecord 的 data_payload），避免泄露结构化 PII；
        数值字段（sleep_hours 等）不构成直接 PII，保留用于统计。"""
        counts: dict[str, int] = {}

        data_drafts = (await self.db.execute(select(DataDraft).where(DataDraft.user_id == user_id))).scalars().all()
        for dd in data_drafts:
            dd.data_payload = {}
        counts["data_drafts"] = len(data_drafts)

        structured_assessments = (
            (await self.db.execute(select(StructuredAssessment).where(StructuredAssessment.user_id == user_id)))
            .scalars()
            .all()
        )
        for sa in structured_assessments:
            sa.data_payload = {}
        counts["structured_assessments"] = len(structured_assessments)

        physiological_records = (
            (await self.db.execute(select(PhysiologicalRecord).where(PhysiologicalRecord.user_id == user_id)))
            .scalars()
            .all()
        )
        for pr in physiological_records:
            pr.data_payload = {}
        counts["physiological_records"] = len(physiological_records)

        return counts

    async def _step_unbind_counselor_bindings(self, user_id: int, anonymized_at: datetime) -> None:
        """步骤：软删除活跃咨询师绑定关系（M16 修复：原实现遗漏）。"""
        from app.core.states import BindingStatus

        bindings = (
            (
                await self.db.execute(
                    select(UserCounselorBinding).where(
                        UserCounselorBinding.user_id == user_id,
                        UserCounselorBinding.status == BindingStatus.ACTIVE,
                    )
                )
            )
            .scalars()
            .all()
        )
        for binding in bindings:
            binding.status = BindingStatus.INACTIVE
            binding.unbound_at = anonymized_at

    async def _step_revoke_sessions(self, user_id: int) -> int:
        """步骤：撤销全部未吊销的 refresh token session，返回撤销数量。"""
        from datetime import datetime as dt

        from app.models.auth import RefreshTokenSession

        sessions = (
            (
                await self.db.execute(
                    select(RefreshTokenSession).where(
                        RefreshTokenSession.user_id == user_id,
                        RefreshTokenSession.revoked_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        revoked_at = dt.now(timezone.utc).replace(tzinfo=None)
        for s in sessions:
            s.revoked_at = revoked_at
        return len(sessions)

    async def _step_delete_risk_assessments(self, user_id: int, *, keep_legal_records: bool) -> int:
        """步骤：根据 keep_legal_records 决定是否物理删除风险评估记录，返回删除数。"""
        if keep_legal_records:
            return 0
        risk_assessments = (
            (await self.db.execute(select(RiskAssessment).where(RiskAssessment.user_id == user_id))).scalars().all()
        )
        for ra in risk_assessments:
            await self.db.delete(ra)
        return len(risk_assessments)
