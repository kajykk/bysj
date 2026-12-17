from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.degradation import record_silent_degradation
from app.core.model_engine import model_engine
from app.core.model_engine.text_fusion import persistent_text_risk_level
from app.core.risk_thresholds import MODALITY_RISK_THRESHOLDS, ensure_finite_score
from app.models.assessment import (
    DataDraft,
    PhysiologicalRecord,
    StructuredAssessment,
    TextEntry,
)
from app.models.risk import RiskAssessment
from app.schemas.review import ReviewPriority, ReviewTaskCreate
from app.services.review_service import ReviewService
from app.services.risk_assessment_latest import save_latest_assessment
from app.services.risk_service import RiskService

logger = logging.getLogger(__name__)

# P1-15 / F-03：评估统计卡的风险分档阈值。
# 与前端 src/views/user/utils/assessmentHistory.ts 的 summarizeAssessmentHistory
# 逐条分档口径一致（high 62 / moderate 42 / mild 22，即 fusion 档），
# 避免统计卡与列表页对同一条记录给出不同分档。阈值取 SSOT 常量而非字面量。
_FUSION_THRESHOLDS = MODALITY_RISK_THRESHOLDS["fusion"]
_HIGH_SCORE = _FUSION_THRESHOLDS["high"]
_MODERATE_SCORE = _FUSION_THRESHOLDS["moderate"]
_MILD_SCORE = _FUSION_THRESHOLDS["mild"]

# M18 修复：将 save_assessment_result 的核心逻辑下沉到 service 层，避免反向依赖 API 层
_PHYSIO_FEATURE_LABELS: dict[str, str] = {
    "sleep_hours": "睡眠时长",
    "sleep_quality": "睡眠质量",
    "heart_rate": "心率",
    "steps": "步数",
    "exercise_minutes": "运动时长",
    "systolic_bp": "收缩压",
    "diastolic_bp": "舒张压",
}


class UserDataService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _save_assessment_result(
        self,
        result: dict,
        user_id: int,
        assessment_type: str,
        payload: dict | None = None,
    ) -> RiskAssessment | None:
        """保存评估结果到数据库（内联实现，避免反向依赖 API 层）。

        M18 修复：将 save_assessment_result 核心逻辑下沉到 service 层。
        不自动 commit，由调用方管理事务（配合 M19 的事务一致性修复）。

        R01：返回新建的 ``RiskAssessment``（无效风险分时不保存，返回 ``None``），
        供文本自评链路把 ``risk_report_id`` 指向本次评估。
        """
        structured_score: float | None = None
        text_score: float | None = None
        physio_score: float | None = None

        if assessment_type == "text":
            sentiment = result.get("sentiment_score")
            text_score = (
                round(sentiment * 100, 2)
                if sentiment is not None
                else result.get("risk_score")
            )
        elif assessment_type == "physiological":
            physio_score = (
                result.get("risk_score")
                if result.get("risk_score") is not None
                else None
            )

        models_used = result.get("model_used", [])
        if isinstance(models_used, str):
            models_used = [models_used]

        if assessment_type == "physiological":
            risk_factors = self._generate_physio_factors(result, payload)
        elif assessment_type == "text":
            risk_factors = (
                result.get("risk_factors", result.get("crisis_keywords", [])) or []
            )
        else:
            risk_factors = result.get("risk_factors") or []

        # C-04 修复：使用显式 None 检查，避免合法的 0 分被跳过保存
        raw_score = result.get("risk_score")
        risk_score_value = float(raw_score) if raw_score is not None else 0.0
        if risk_score_value < 0:
            logger.warning(
                "Skipped saving %s assessment for user %s (invalid risk_score=%s)",
                assessment_type,
                user_id,
                risk_score_value,
            )
            return None

        risk = RiskAssessment(
            user_id=user_id,
            risk_score=risk_score_value,
            risk_level=(
                result.get("risk_level") if result.get("risk_level") is not None else 0
            ),
            structured_score=structured_score,
            text_score=text_score,
            physiological_score=physio_score,
            models_used=models_used,
            risk_factors=risk_factors,
            assessment_type=assessment_type,
            is_latest=True,
        )
        # 取锁 → 清旧 → 插新，避免并发提交撞 uq_risk_assessments_latest
        # （见 app/services/risk_assessment_latest.py）。
        await save_latest_assessment(self.db, risk)
        risk_service = RiskService(self.db)
        await risk_service.trigger_warning_for_risk(risk)
        # REV-2026-10-20 (S6)：坏干预模板不得让整个请求回滚。
        # 原实现直接 await generate_intervention_for_risk；_create_plan_from_template
        # 对空 task_list / 非 list / duration<=0 抛 ValueError，异常冒泡后
        # 文本/生理链路的端点直接 500 —— 用户刚写的日记正文与评估一起丢失。
        # 用 savepoint 隔离，失败只降级干预计划（预警与评估保留），并计数上报。
        try:
            async with self.db.begin_nested():
                await risk_service.generate_intervention_for_risk(risk)
        except Exception:
            record_silent_degradation(
                "services.user_data_service.intervention_generation_failed"
            )
            logger.exception(
                "intervention generation failed (assessment kept) user_id=%s type=%s",
                risk.user_id,
                assessment_type,
            )
        return risk

    @staticmethod
    def _generate_physio_factors(
        result: dict, payload: dict | None = None
    ) -> list[dict]:
        """生成生理数据风险因素列表（从 model_predict.py 内联，避免反向依赖）。"""
        factors: list[dict] = []
        physio_data = (payload or {}).get("physiological", {}) or result.get(
            "physiological_data", {}
        )
        data_quality = result.get("data_quality", "partial")

        for key, label in _PHYSIO_FEATURE_LABELS.items():
            if key == "sleep_hours":
                sleep = physio_data.get("sleep_hours")
                if sleep is not None:
                    try:
                        s = float(sleep)
                        if s < 6:
                            factors.append(
                                {
                                    "feature": label,
                                    "importance": round((6 - s) / 6, 2),
                                    "direction": "睡眠不足",
                                }
                            )
                        elif s > 10:
                            factors.append(
                                {
                                    "feature": label,
                                    "importance": 0.5,
                                    "direction": "睡眠过长",
                                }
                            )
                    except (TypeError, ValueError):
                        pass
            elif key == "heart_rate":
                hr = physio_data.get("heart_rate")
                if hr is not None:
                    try:
                        h = float(hr)
                        if h >= 90:
                            factors.append(
                                {
                                    "feature": label,
                                    "importance": min(round((h - 80) / 30, 2), 1.0),
                                    "direction": "偏高",
                                }
                            )
                    except (TypeError, ValueError):
                        pass
            elif key == "steps":
                steps = physio_data.get("steps")
                if steps is not None:
                    try:
                        st = float(steps)
                        if st < 3000:
                            factors.append(
                                {
                                    "feature": label,
                                    "importance": min(
                                        round((3000 - st) / 3000, 2), 1.0
                                    ),
                                    "direction": "活动过少",
                                }
                            )
                    except (TypeError, ValueError):
                        pass
            elif key == "exercise_minutes":
                ex = physio_data.get("exercise_minutes")
                if ex is not None:
                    try:
                        e = float(ex)
                        if e < 15:
                            factors.append(
                                {
                                    "feature": label,
                                    "importance": min(round((15 - e) / 15, 2), 1.0),
                                    "direction": "运动不足",
                                }
                            )
                    except (TypeError, ValueError):
                        pass

        if not factors and data_quality == "poor":
            factors.append(
                {
                    "feature": "数据质量",
                    "importance": 0.5,
                    "direction": "生理数据不足，建议补充更多指标",
                }
            )

        factors.sort(key=lambda f: f["importance"], reverse=True)
        return factors[:5]

    async def upsert_draft(
        self, user_id: int, draft_type: str, data_payload: dict
    ) -> int:
        stmt = select(DataDraft).where(
            DataDraft.user_id == user_id, DataDraft.draft_type == draft_type
        )
        draft = (await self.db.execute(stmt)).scalar_one_or_none()
        if draft:
            draft.data_payload = data_payload
            # M-33 修复：DataDraft.updated_at 为 naive DateTime 列，需用 naive UTC 与其他列保持一致
            draft.updated_at = datetime.now(UTC).replace(tzinfo=None)
        else:
            draft = DataDraft(
                user_id=user_id, draft_type=draft_type, data_payload=data_payload
            )
            self.db.add(draft)
        await self.db.commit()
        await self.db.refresh(draft)
        return draft.id

    async def get_draft(self, user_id: int, draft_type: str) -> DataDraft | None:
        stmt = select(DataDraft).where(
            DataDraft.user_id == user_id, DataDraft.draft_type == draft_type
        )
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def analyze_text(
        self,
        user_id: int,
        entry_type: str,
        content: str,
        emotion_tags: list[str],
        mood_score: int | None,
    ) -> dict:
        entry = TextEntry(
            user_id=user_id,
            entry_type=entry_type,
            content=content,
            emotion_tags=emotion_tags,
            mood_score=mood_score,
        )
        self.db.add(entry)
        await self.db.flush()

        result = await model_engine.predict_text(content)
        # M-Svc-11 修复：使用 .get() 防御 KeyError，避免模型返回结果缺少字段时崩溃
        entry.sentiment_score = result.get("sentiment_score")
        entry.sentiment_label = result.get("sentiment_label")

        risk_score = round(float(result.get("sentiment_score", 0)) * 100, 2)
        risk_result = {
            **result,
            "risk_score": risk_score,
            # 仅覆盖“传给持久化的副本”，原始 result/API 响应的 null 不变。
            "risk_level": persistent_text_risk_level(result),
        }
        # R01：与 /model/predict/text 同口径判定是否需要人工复核。
        needs_review = bool(
            result.get("requires_human_review")
            or result.get("review_required")
            or result.get("crisis_override")
        )
        # M18 修复：内联 save_assessment_result 逻辑，避免 services 层反向依赖 API 层
        # M19 修复：将 commit 移到 save_assessment_result 之后，确保文本记录和风险评估在同一事务内提交
        assessment = await self._save_assessment_result(
            risk_result, user_id, "text", {"text": content}
        )
        # R01：第一步（文本 + 评估）先提交；复核任务作为第二步创建，
        # 失败不回滚学生已提交的文本与评估记录。
        await self.db.commit()

        review_required, review_task_id, review_priority, review_status = (
            await self._create_text_review_task(
                user_id=user_id,
                result=result,
                risk_result=risk_result,
                assessment=assessment,
                needs_review=needs_review,
            )
        )

        return {
            "entry_id": entry.id,
            "sentiment_score": entry.sentiment_score,
            "sentiment_label": entry.sentiment_label,
            "review_required": review_required,
            "review_task_id": review_task_id,
            "review_priority": review_priority,
            "review_status": review_status,
        }

    @staticmethod
    def _text_review_priority(
        result: dict, risk_level: int
    ) -> ReviewPriority:
        """复核优先级映射（与 /model/predict/text 的 _create_review_task 同口径）。"""
        if result.get("crisis_override"):
            return ReviewPriority.CRISIS_REVIEW
        if risk_level >= 3:
            return ReviewPriority.HIGH_RISK_REVIEW
        return ReviewPriority.NORMAL_REVIEW

    async def _create_text_review_task(
        self,
        *,
        user_id: int,
        result: dict,
        risk_result: dict,
        assessment: RiskAssessment | None,
        needs_review: bool,
    ) -> tuple[bool, int | None, str | None, str]:
        """文本自评的第二步：创建/合并人工复核任务。

        返回 ``(review_required, review_task_id, review_priority, review_status)``。
        ``review_status`` 取值见 R01 契约：created / merged / not_required / failed。

        失败处理：只登记 ``review_task_create_failed`` 指标与错误日志，不向上
        抛出、不回滚已提交的文本与评估（事务边界见 ``analyze_text``）。
        """
        if not needs_review:
            return False, None, None, "not_required"
        if assessment is None:
            return True, None, None, "failed"

        # risk_level 为空但需复核时保守下限取 1（持久化副本已由
        # persistent_text_risk_level 保证非空，这里再兜一层防御）。
        risk_level = int(risk_result.get("risk_level") or 1)

        raw_score = risk_result.get("risk_score")
        if raw_score is None:
            raw_score = result.get("distress_score")
        if raw_score is None and result.get("sentiment_score") is not None:
            raw_score = float(result["sentiment_score"]) * 100

        priority = self._text_review_priority(result, risk_level)
        triggers = result.get("review_triggers") or result.get("review_reasons") or []
        if not isinstance(triggers, list):
            triggers = [str(triggers)]

        review_task = None
        failure: BaseException | None = None
        review_status = "failed"
        try:
            risk_score = ensure_finite_score(
                float(raw_score) if raw_score is not None else 0.0,
                context="user_data_service.text_review.risk_score",
            )
            # review_tasks 有 0–100 CHECK；越界但有限的上游分数钳到合法区间。
            risk_score = max(0.0, min(100.0, risk_score))
            review_data = ReviewTaskCreate(
                user_id=user_id,
                risk_report_id=assessment.id,
                risk_level=risk_level,
                risk_score=risk_score,
                review_triggers=[str(t) for t in triggers],
                crisis_override=bool(result.get("crisis_override")),
                priority=priority,
            )
            review_service = ReviewService(self.db)
            review_task = await review_service.create_review_task(review_data)
            review_status = review_service.last_creation_status
        except Exception as exc:
            failure = exc

        # 指标与日志放在捕获之外：既保证失败可观测，也让“降级处理”本身
        # 不依赖 except 块内的二次调用（异常对象原样带入日志）。
        if failure is not None:
            record_silent_degradation(
                "services.user_data_service.review_task_create_failed"
            )
            logger.error(
                "review_task_create_failed user_id=%s risk_level=%s: %s",
                user_id,
                risk_level,
                failure,
                exc_info=failure,
            )
            return True, None, None, "failed"

        return (
            True,
            review_task.id if review_task is not None else None,
            # 合并场景返回实际任务上的优先级（可能已被既有高危任务抬高），
            # 不能只回传本次提交计算出的较低优先级。
            review_task.priority
            if review_task is not None
            else priority.value,
            review_status,
        )

    async def record_physiological(self, user_id: int, payload: dict) -> int:
        allowed_fields = {
            "source",
            "sleep_hours",
            "sleep_quality",
            "exercise_minutes",
            "heart_rate",
            "systolic_bp",
            "diastolic_bp",
            "steps",
            "data_payload",
        }
        safe_payload = {k: v for k, v in payload.items() if k in allowed_fields}
        if "data_payload" not in safe_payload or safe_payload["data_payload"] is None:
            safe_payload["data_payload"] = {}
        record = PhysiologicalRecord(user_id=user_id, **safe_payload)
        self.db.add(record)
        # M19 修复：将 commit 移到 save_assessment_result 之后，确保生理记录和风险评估在同一事务内提交
        await self.db.flush()

        prediction_payload = {
            "sleep_hours": safe_payload.get("sleep_hours"),
            "sleep_quality": safe_payload.get("sleep_quality"),
            "exercise_minutes": safe_payload.get("exercise_minutes"),
            "heart_rate": safe_payload.get("heart_rate"),
            "systolic_bp": safe_payload.get("systolic_bp"),
            "diastolic_bp": safe_payload.get("diastolic_bp"),
            "steps": safe_payload.get("steps"),
        }
        prediction_payload = {
            k: v for k, v in prediction_payload.items() if v is not None
        }
        if prediction_payload:
            result = await model_engine.predict_physiological(prediction_payload)
            # M18 修复：内联 save_assessment_result 逻辑，避免 services 层反向依赖 API 层
            await self._save_assessment_result(
                result, user_id, "physiological", {"physiological": prediction_payload}
            )

        await self.db.commit()
        await self.db.refresh(record)
        return record.id

    async def get_history_stats(self, user_id: int) -> dict:
        """评估历史统计（P1-15 / F-03 修复）。

        原前端对 structured/text/physiological **各发一次** ``page_size:200``
        请求（``type`` 是单值参数，一次拿不到全部类型）再合并 filter：数据超
        200 条时分子截断、分母不截断；且一次页面打开最多传输 600 条完整记录
        （text 类型含用户正文）。改为单条 SQL 的标量子查询聚合，一次往返。

        分档口径与前端 ``summarizeAssessmentHistory`` 逐条计算一致：
        只统计有 0-100 风险分的结构化记录（``score`` 为 NULL 时
        ``score >= 阈值`` 为 NULL，不计入任何档，与前端 ``extractScore``
        返回 null 时 ``continue`` 的行为一致）。
        """

        def _count_stmt(model, *conditions):
            stmt = select(func.count()).select_from(model)
            for cond in conditions:
                stmt = stmt.where(cond)
            return stmt.scalar_subquery()

        stmt = select(
            _count_stmt(StructuredAssessment, StructuredAssessment.user_id == user_id).label(
                "structured"
            ),
            _count_stmt(TextEntry, TextEntry.user_id == user_id).label("text"),
            _count_stmt(
                PhysiologicalRecord, PhysiologicalRecord.user_id == user_id
            ).label("physiological"),
            _count_stmt(
                StructuredAssessment,
                StructuredAssessment.user_id == user_id,
                StructuredAssessment.score >= _HIGH_SCORE,
            ).label("high_risk"),
            _count_stmt(
                StructuredAssessment,
                StructuredAssessment.user_id == user_id,
                StructuredAssessment.score >= _MODERATE_SCORE,
                StructuredAssessment.score < _HIGH_SCORE,
            ).label("medium_risk"),
            _count_stmt(
                StructuredAssessment,
                StructuredAssessment.user_id == user_id,
                StructuredAssessment.score >= _MILD_SCORE,
                StructuredAssessment.score < _MODERATE_SCORE,
            ).label("low_risk"),
        )
        row = (await self.db.execute(stmt)).one()
        structured = int(row.structured or 0)
        text = int(row.text or 0)
        physiological = int(row.physiological or 0)
        return {
            "total": structured + text + physiological,
            "structured": structured,
            "text": text,
            "physiological": physiological,
            "high_risk": int(row.high_risk or 0),
            "medium_risk": int(row.medium_risk or 0),
            "low_risk": int(row.low_risk or 0),
        }

    async def get_history(
        self,
        user_id: int,
        data_type: str,
        page: int,
        page_size: int,
        start_dt: datetime | None = None,
        end_dt: datetime | None = None,
    ) -> dict:
        if start_dt and end_dt and start_dt > end_dt:
            raise ValueError("开始时间不能晚于结束时间")
        offset = (page - 1) * page_size
        normalized_type = (data_type or "").strip().lower()

        if normalized_type == "structured":
            stmt = (
                select(StructuredAssessment)
                .where(StructuredAssessment.user_id == user_id)
                .order_by(
                    StructuredAssessment.created_at.desc(),
                    StructuredAssessment.id.desc(),
                )
            )
            count_stmt = (
                select(func.count())
                .select_from(StructuredAssessment)
                .where(StructuredAssessment.user_id == user_id)
            )
            if start_dt:
                stmt = stmt.where(StructuredAssessment.created_at >= start_dt)
                count_stmt = count_stmt.where(
                    StructuredAssessment.created_at >= start_dt
                )
            if end_dt:
                stmt = stmt.where(StructuredAssessment.created_at <= end_dt)
                count_stmt = count_stmt.where(StructuredAssessment.created_at <= end_dt)
            rows = (
                (await self.db.execute(stmt.offset(offset).limit(page_size)))
                .scalars()
                .all()
            )
            total = (await self.db.execute(count_stmt)).scalar_one()
            items = [
                {
                    "id": row.id,
                    "type": "structured",
                    "created_at": row.created_at,
                    "data": {
                        "assessment_type": row.assessment_type,
                        "score": row.score,
                        "severity": row.severity,
                        "data_payload": row.data_payload,
                    },
                }
                for row in rows
            ]
        elif normalized_type == "text":
            stmt = (
                select(TextEntry)
                .where(TextEntry.user_id == user_id)
                .order_by(
                    TextEntry.created_at.desc(),
                    TextEntry.id.desc(),
                )
            )
            count_stmt = (
                select(func.count())
                .select_from(TextEntry)
                .where(TextEntry.user_id == user_id)
            )
            if start_dt:
                stmt = stmt.where(TextEntry.created_at >= start_dt)
                count_stmt = count_stmt.where(TextEntry.created_at >= start_dt)
            if end_dt:
                stmt = stmt.where(TextEntry.created_at <= end_dt)
                count_stmt = count_stmt.where(TextEntry.created_at <= end_dt)
            rows = (
                (await self.db.execute(stmt.offset(offset).limit(page_size)))
                .scalars()
                .all()
            )
            total = (await self.db.execute(count_stmt)).scalar_one()
            items = [
                {
                    "id": row.id,
                    "type": "text",
                    "created_at": row.created_at,
                    "data": {
                        "entry_type": row.entry_type,
                        "content": row.content,
                        "mood_score": row.mood_score,
                        "sentiment_score": row.sentiment_score,
                        "sentiment_label": row.sentiment_label,
                    },
                }
                for row in rows
            ]
        elif normalized_type in {"physiological", "physio", "record"}:
            stmt = (
                select(PhysiologicalRecord)
                .where(PhysiologicalRecord.user_id == user_id)
                # ROUND_25 (B 摊): recorded_at 非唯一 ⇒ 同秒并列时翻页会重复/漏行；补 id 次级键
                .order_by(
                    PhysiologicalRecord.recorded_at.desc(), PhysiologicalRecord.id.desc()
                )
            )
            count_stmt = (
                select(func.count())
                .select_from(PhysiologicalRecord)
                .where(PhysiologicalRecord.user_id == user_id)
            )
            if start_dt:
                stmt = stmt.where(PhysiologicalRecord.recorded_at >= start_dt)
                count_stmt = count_stmt.where(
                    PhysiologicalRecord.recorded_at >= start_dt
                )
            if end_dt:
                stmt = stmt.where(PhysiologicalRecord.recorded_at <= end_dt)
                count_stmt = count_stmt.where(PhysiologicalRecord.recorded_at <= end_dt)
            rows = (
                (await self.db.execute(stmt.offset(offset).limit(page_size)))
                .scalars()
                .all()
            )
            total = (await self.db.execute(count_stmt)).scalar_one()
            items = [
                {
                    "id": row.id,
                    "type": "physiological",
                    "created_at": row.recorded_at,
                    "data": {
                        "source": row.source,
                        "sleep_hours": row.sleep_hours,
                        "sleep_quality": row.sleep_quality,
                        "exercise_minutes": row.exercise_minutes,
                        "heart_rate": row.heart_rate,
                        "steps": row.steps,
                        "data_payload": row.data_payload,
                    },
                }
                for row in rows
            ]
        else:
            raise ValueError(f"不支持的数据类型: {data_type}")

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
        }
