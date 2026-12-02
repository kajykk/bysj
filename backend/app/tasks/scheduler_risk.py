"""调度器任务域：每日风险扫描（RES-P3-002 keyset 分页）。（W2-1c 2026-12-02，自 app/tasks/scheduler.py 按任务域拆出）"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, insert, literal, not_, select

from app.core.contracts import USER_ROLE_USER
from app.core.database import AsyncSessionLocal
from app.models.risk import RiskAssessment, WarningNotification, WarningSetting
from app.models.user import User, UserCounselorBinding
from app.tasks.scheduler_support import _NOTIFY_MAX_ATTEMPTS, _notify_warning, _to_aware_utc

logger = logging.getLogger(__name__)


# RES-P3-002: 每日风险扫描分页大小 (keyset 游标分页, 避免一次性加载全部活跃用户)
_RISK_SCAN_PAGE_SIZE = 500


async def _daily_risk_scan_impl():
    async with AsyncSessionLocal() as db:
        # RES-P3-002 修复: keyset 游标分页 (每批 500), 替代一次性 .all() 全量加载.
        # 用户规模大时全量加载会同时占满内存与连接; 分页后单批内存有界, 长列表可中断续跑.
        scanned_count = 0
        warning_count = 0
        pages_committed = 0
        # AUDIT-2026-10-08 (P2-daily-risk-scan)：按**页**提交 + 按页发送通知。
        #
        # 原实现在整个 while 循环结束后才 commit 一次，而本任务
        # soft_time_limit=270s（time_limit=300s）。一旦扫描中途超时，
        # SoftTimeLimitExceeded 会让这**一个长事务**整体回滚 ——
        # 前面若干页已经生成的告警全部丢失，且日志只报 "will retry"，
        # 看不出丢了多少页。心理健康场景下「高危用户未生成告警」等同漏报。
        #
        # 改为按页提交后，超时最多丢**当前正在处理的那一页**，此前各页独立落盘。
        #
        # 幂等前提（与 _daily_intervention_check_impl 的按 plan 提交同理）：
        # 告警写入是原子 INSERT ... WHERE NOT EXISTS，去重条件为
        # 「同 user_id + trigger_reason 含'超过N天未评估' + created_at 在近 1 天」。
        # 该条件查询的是**已提交**的数据，故重试重跑时已落盘的页会被去重跳过，
        # 不会重复告警、也不会重复推送。
        # （该 LIKE 模式原本写死为 '%超过7天未评估%' 而恒不命中，已在本轮一并
        #   修正 —— 详见下方 dedupe_condition 处注释。）
        #
        # 通知同样改为按页发送：若仍攒到最后统一发，超时时已提交页的告警会
        # 落库但无人知晓 —— 那正是 H-ML-6 要消除的「DB 有记录但咨询师不知道」。
        # 发送点始终在 commit **之后**，H-ML-6 的语义不变。
        failed_notifications: list[int] = []

        last_user_id: int | None = None
        while True:
            conditions = [User.role == USER_ROLE_USER, User.status == "active"]
            if last_user_id is not None:
                conditions.append(User.id > last_user_id)
            active_users_stmt = (
                select(User)
                .where(*conditions)
                .order_by(User.id)
                .limit(_RISK_SCAN_PAGE_SIZE)
            )
            users = (await db.execute(active_users_stmt)).scalars().all()
            if not users:
                break
            last_user_id = users[-1].id

            # PERF-2026-10-06: 消除 N+1。
            # 原实现对每个用户单独发 3 条查询（latest_risk / WarningSetting /
            # UserCounselorBinding），1 万活跃用户 = 3 万次往返 + 500 次分页，
            # 且整段在同一事务内。改为**按页批量预取**：3×N → 3（每页固定 3 条）。
            user_ids = [u.id for u in users]
            scanned_count += len(users)

            # 1) 本页全部用户的最新风险评估（沿用 PERF-P2-002 的 is_latest 标志）
            latest_risk_stmt = select(RiskAssessment).where(
                RiskAssessment.user_id.in_(user_ids),
                RiskAssessment.is_latest.is_(True),
            )
            latest_risk_map = {
                r.user_id: r
                for r in (await db.execute(latest_risk_stmt)).scalars().all()
            }

            # 2) 仅对「超过 7 天未评估且风险 >= 2」的用户批量取阈值设置
            stale_high_risk_ids: list[int] = []
            for uid in user_ids:
                risk = latest_risk_map.get(uid)
                if risk is None:
                    continue
                days = (datetime.now(UTC) - _to_aware_utc(risk.created_at)).days
                if days > 7 and risk.risk_level >= 2:
                    stale_high_risk_ids.append(uid)

            setting_map: dict[int, WarningSetting] = {}
            if stale_high_risk_ids:
                setting_stmt = select(WarningSetting).where(
                    WarningSetting.user_id.in_(stale_high_risk_ids)
                )
                setting_map = {
                    s.user_id: s for s in (await db.execute(setting_stmt)).scalars().all()
                }

            # 3) 仅对「达到阈值」的用户批量取咨询师绑定
            eligible_ids = [
                uid
                for uid in stale_high_risk_ids
                if latest_risk_map[uid].risk_level
                >= (setting_map[uid].threshold_level if uid in setting_map else 2)
            ]
            binding_map: dict[int, UserCounselorBinding] = {}
            if eligible_ids:
                bind_stmt = select(UserCounselorBinding).where(
                    UserCounselorBinding.user_id.in_(eligible_ids),
                    UserCounselorBinding.status == "active",
                )
                binding_map = {
                    b.user_id: b
                    for b in (await db.execute(bind_stmt)).scalars().unique().all()
                }

            # AUDIT-2026-10-08：本页待发通知。按页提交后即发送并清空，
            # 不再攒到循环结束（那样超时会让已落库的页无人知晓）。
            page_notifications: list[tuple[int, int, int, str, int | None]] = []

            for user in users:
                latest_risk = latest_risk_map.get(user.id)
                if latest_risk is None:
                    continue

                days_since = (
                    datetime.now(UTC) - _to_aware_utc(latest_risk.created_at)
                ).days
                if days_since > 7 and latest_risk.risk_level >= 2:
                    setting = setting_map.get(user.id)
                    threshold = setting.threshold_level if setting else 2

                    if latest_risk.risk_level >= threshold:
                        binding = binding_map.get(user.id)
                        trigger_reason = (
                            f"用户风险等级{latest_risk.risk_level}级且超过"
                            f"{days_since}天未评估，建议关注"
                        )
                        # H-ML-7 修复: 检查 + 插入合并为单条原子 INSERT ... WHERE NOT EXISTS,
                        # 消除 TOCTOU 竞态 (原实现先 SELECT 再 INSERT, 两个并发扫描/重试窗口内
                        # 会重复插入同原因告警). returning() 拿到自增 id, 空结果即重复, 跳过.
                        dedupe_condition = and_(
                            WarningNotification.user_id == user.id,
                            # AUDIT-2026-10-08 (P2-daily-risk-scan)：模式必须与
                            # trigger_reason 的**实际生成格式**一致。
                            # 原写死 "%超过7天未评估%"，但 trigger_reason 里的
                            # 天数是变量（f"...且超过{days_since}天未评估..."），
                            # 而本分支的进入条件是 days_since > 7（即 >= 8）——
                            # 实测 days=8/9/10/30 全部不匹配，只有 days 恰好为 7
                            # 才命中，而 7 根本进不来。**去重条件恒不命中**。
                            #
                            # 后果不仅是「同一用户每天重复告警」：按页提交后若
                            # 超时重试，已落盘的页不会被去重跳过 → 重复告警 +
                            # 重复推送。故这里必须一并修正。
                            WarningNotification.trigger_reason.like("%超过%天未评估%"),
                            # H-ML-5 修复: DB 列为 naive datetime, 使用 naive UTC 比较
                            WarningNotification.created_at
                            >= datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1),
                        )
                        insert_stmt = (
                            insert(WarningNotification)
                            .from_select(
                                [
                                    WarningNotification.user_id,
                                    WarningNotification.risk_assessment_id,
                                    WarningNotification.previous_level,
                                    WarningNotification.current_level,
                                    WarningNotification.trigger_reason,
                                    WarningNotification.counselor_id,
                                    WarningNotification.is_read,
                                    WarningNotification.is_handled,
                                ],
                                select(
                                    literal(user.id),
                                    literal(latest_risk.id),
                                    literal(latest_risk.risk_level),
                                    literal(latest_risk.risk_level),
                                    literal(trigger_reason),
                                    literal(binding.counselor_id if binding else None),
                                    literal(False),
                                    literal(False),
                                ).where(
                                    not_(
                                        select(1).where(dedupe_condition).exists()
                                    )
                                ),
                            )
                            .returning(WarningNotification.id)
                        )
                        inserted_id = (
                            await db.execute(insert_stmt)
                        ).scalar_one_or_none()
                        if inserted_id is not None:
                            warning_count += 1
                            # H-ML-6 修复：先收集通知，等 commit 成功后再发送
                            # 原 flush 后立即 notify，若 commit 失败 rollback，用户收到告警但 DB 无记录
                            page_notifications.append(
                                (
                                    user.id,
                                    inserted_id,
                                    latest_risk.risk_level,
                                    trigger_reason,
                                    binding.counselor_id if binding else None,
                                )
                            )

            # AUDIT-2026-10-08 (P2-daily-risk-scan)：按页提交。
            # 本页告警在这一步独立落盘 —— 后续页（或本页发通知时）若超时/失败，
            # 已提交的页不受影响。放在发通知**之前**，保持 H-ML-6 的
            # 「先落库再推送」语义：commit 失败则本页一条通知都不发。
            await db.commit()
            pages_committed += 1

            # AUDIT-2026-09-28-P0-2：收集推送失败的预警，汇总上报
            for (
                user_id,
                warning_id,
                risk_level,
                trigger_reason,
                counselor_id,
            ) in page_notifications:
                ok = await _notify_warning(
                    user_id,
                    warning_id,
                    risk_level,
                    trigger_reason,
                    counselor_id,
                    db=db,
                )
                if not ok:
                    failed_notifications.append(warning_id)

            if len(users) < _RISK_SCAN_PAGE_SIZE:
                break

        # 兜底提交：无活跃用户时循环一次都没进，仍需一次 commit，
        # 保证调用方（含既有测试）观察到的提交语义不变。
        await db.commit()
        logger.info(
            "Daily risk scan summary: scanned=%d users, generated=%d warnings, "
            "pages_committed=%d",
            scanned_count,
            warning_count,
            pages_committed,
        )

        # AUDIT-2026-09-28-P0-2：汇总上报推送失败的预警（原先失败被完全吞掉）。
        # 通知本身已在每页 commit 之后发送（见上），此处只做汇总。
        if failed_notifications:
            logger.error(
                "AUDIT-P0-2 本次风险扫描有 %d/%d 条预警未送达咨询师（已重试 %d 次仍失败），"
                "需人工或兜底任务补发. warning_ids=%s",
                len(failed_notifications),
                warning_count,
                _NOTIFY_MAX_ATTEMPTS,
                failed_notifications[:100],
            )
            # AUDIT-2026-10-05: 批量漏报单条已上报, 此处再上报一次汇总 ——
            # 一次扫描成片失败意味着问题不是单点连接抖动, 需要按事件聚类告警。
            try:
                from app.core.sentry import capture_message

                capture_message(
                    f"风险扫描批量漏报: {len(failed_notifications)}/"
                    f"{warning_count} 条预警未送达咨询师",
                    level="error",
                )
            except Exception:  # noqa: BLE001
                logger.debug("Sentry capture_message 调用失败", exc_info=True)
