"""R01：文本自评接入人工复核闭环（后端服务层）。

覆盖：
- 明确危机 -> crisis_review，risk_report_id 指向本次评估；
- 非明确危机 -> high_risk_review，crisis_override=False；
- 第三人称/否定且无其他复核原因 -> 不生成任务；
- 疑似概率 -> normal_review，risk_level 保守下限 1；
- 重复提交 -> 合并同一条 pending 任务（不新增重复任务）；
- 复核任务创建失败 -> 文本与评估保留，review_status=failed，指标可见；
- 非有限风险分 -> 不创建任务（不伪造 NaN/Inf）。
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.assessment import TextEntry
from app.models.review import ReviewTask
from app.models.risk import RiskAssessment
from app.services.review_service import ReviewService
from app.services.user_data_service import UserDataService


def _prediction(**overrides) -> dict:
    base = {
        "sentiment_score": 0.45,
        "sentiment_label": "negative",
        "risk_level": None,
        "risk_score": 45.0,
        "distress_score": 45.0,
        "model_used": ["text_improved_bilingual_model"],
        "risk_factors": [],
        "requires_human_review": False,
        "review_reasons": [],
    }
    base.update(overrides)
    return base


async def _analyze(db_session, prediction: dict, content: str = "测试文本") -> dict:
    with patch("app.services.user_data_service.model_engine") as mock_engine:
        mock_engine.predict_text = AsyncMock(return_value=prediction)
        service = UserDataService(db_session)
        return await service.analyze_text(1, "journal", content, [], 5)


async def _review_tasks(db_session, user_id: int = 1) -> list[ReviewTask]:
    return (
        (
            await db_session.execute(
                select(ReviewTask)
                .where(ReviewTask.user_id == user_id)
                .execution_options(tenant_exempt="test_row_verification")
            )
        )
        .scalars()
        .all()
    )


async def _latest_text_assessment(db_session, user_id: int = 1) -> RiskAssessment:
    return (
        await db_session.execute(
            select(RiskAssessment)
            .where(
                RiskAssessment.user_id == user_id,
                RiskAssessment.assessment_type == "text",
                RiskAssessment.is_latest.is_(True),
            )
        )
    ).scalar_one()


def _metric_value(location: str) -> float:
    from app.core.metrics import silent_degradation_total

    return sum(
        value
        for labels, value in silent_degradation_total.collect()
        if labels.get("location") == location
    )


@pytest.mark.asyncio
async def test_explicit_crisis_creates_crisis_review(db_session, seeded_user_id):
    prediction = _prediction(
        sentiment_score=0.9,
        risk_level=4,
        risk_score=92.0,
        distress_score=92.0,
        crisis_detected=True,
        critical_intent=True,
        crisis_override=True,
        requires_human_review=True,
        review_reasons=["crisis_detected", "crisis_override"],
    )
    result = await _analyze(db_session, prediction)

    assert result["review_required"] is True
    assert result["review_status"] == "created"
    assert result["review_priority"] == "crisis_review"
    assert result["review_task_id"] is not None

    assessment = await _latest_text_assessment(db_session)
    tasks = await _review_tasks(db_session)
    assert len(tasks) == 1
    task = tasks[0]
    assert task.id == result["review_task_id"]
    assert task.risk_level == 4
    assert task.crisis_override is True
    assert task.priority == "crisis_review"
    assert task.risk_report_id == assessment.id


@pytest.mark.asyncio
async def test_non_critical_crisis_creates_high_risk_review(
    db_session, seeded_user_id
):
    prediction = _prediction(
        sentiment_score=0.5,
        risk_level=3,
        crisis_detected=True,
        critical_intent=False,
        requires_human_review=True,
        review_reasons=["crisis_detected", "crisis_low_confidence"],
    )
    result = await _analyze(db_session, prediction)

    assert result["review_status"] == "created"
    assert result["review_priority"] == "high_risk_review"
    tasks = await _review_tasks(db_session)
    assert len(tasks) == 1
    assert tasks[0].risk_level == 3
    assert tasks[0].crisis_override is False
    assert tasks[0].priority == "high_risk_review"


@pytest.mark.asyncio
async def test_third_person_without_other_reason_creates_no_task(
    db_session, seeded_user_id
):
    prediction = _prediction(
        sentiment_score=0.1,
        third_person_matches=[{"keyword": "自杀"}],
        requires_human_review=False,
        review_reasons=[],
    )
    result = await _analyze(db_session, prediction)

    assert result["review_required"] is False
    assert result["review_status"] == "not_required"
    assert result["review_task_id"] is None
    assert await _review_tasks(db_session) == []


@pytest.mark.asyncio
async def test_suspect_probability_creates_normal_review_with_floor_one(
    db_session, seeded_user_id
):
    prediction = _prediction(
        sentiment_score=0.4,
        text_decision_state="suspect",
        requires_human_review=True,
        review_reasons=["text_suspect_probability"],
    )
    result = await _analyze(db_session, prediction)

    assert result["review_status"] == "created"
    assert result["review_priority"] == "normal_review"
    tasks = await _review_tasks(db_session)
    assert len(tasks) == 1
    assert tasks[0].risk_level == 1
    assert tasks[0].priority == "normal_review"


@pytest.mark.asyncio
async def test_duplicate_submit_merges_single_pending_task(
    db_session, seeded_user_id
):
    crisis = _prediction(
        sentiment_score=0.95,
        risk_level=4,
        risk_score=95.0,
        crisis_detected=True,
        critical_intent=True,
        crisis_override=True,
        requires_human_review=True,
        review_reasons=["crisis_detected", "crisis_override"],
    )
    first = await _analyze(db_session, crisis, content="第一次：明确危机")

    suspect = _prediction(
        sentiment_score=0.4,
        text_decision_state="suspect",
        requires_human_review=True,
        review_reasons=["text_suspect_probability"],
    )
    second = await _analyze(db_session, suspect, content="第二次：疑似")

    tasks = await _review_tasks(db_session)
    assert len(tasks) == 1, "重复提交不得新增 pending 复核任务"
    assert second["review_status"] == "merged"
    assert second["review_task_id"] == first["review_task_id"]
    assert second["review_priority"] == "crisis_review", (
        "合并后的响应优先级必须反映实际任务（已处于危机级），不能回落到本次提交的低优先级"
    )

    task = tasks[0]
    assert task.risk_level == 4  # 风险只能单调升级
    assert task.risk_score == 95.0  # 保留历史峰值
    assert task.priority == "crisis_review"
    assert "crisis_override" in task.review_triggers
    assert "text_suspect_probability" in task.review_triggers


@pytest.mark.asyncio
async def test_review_task_failure_keeps_text_and_assessment(
    db_session, seeded_user_id, caplog
):
    prediction = _prediction(
        sentiment_score=0.95,
        risk_level=4,
        risk_score=95.0,
        crisis_detected=True,
        critical_intent=True,
        crisis_override=True,
        requires_human_review=True,
        review_reasons=["crisis_detected", "crisis_override"],
    )
    location = "services.user_data_service.review_task_create_failed"
    before = _metric_value(location)

    with patch.object(
        ReviewService,
        "create_review_task",
        new=AsyncMock(side_effect=RuntimeError("review task db down")),
    ):
        result = await _analyze(db_session, prediction)

    assert result["review_status"] == "failed"
    assert result["review_task_id"] is None
    assert result["review_priority"] is None
    assert result["entry_id"] > 0
    # 文本与评估记录必须保留
    assert (
        await db_session.execute(select(TextEntry).where(TextEntry.id == result["entry_id"]))
    ).scalar_one() is not None
    assert await _latest_text_assessment(db_session) is not None
    assert await _review_tasks(db_session) == []
    assert _metric_value(location) == before + 1, "失败没有计入降级指标"
    assert any(
        "review_task_create_failed" in record.message for record in caplog.records
    )


@pytest.mark.asyncio
async def test_non_finite_risk_score_creates_no_task(db_session, seeded_user_id):
    assessment = RiskAssessment(
        user_id=1,
        risk_score=10.0,
        risk_level=1,
        models_used=["m"],
        risk_factors=[],
        assessment_type="text",
        is_latest=True,
    )
    db_session.add(assessment)
    await db_session.flush()

    service = UserDataService(db_session)
    result = await service._create_text_review_task(
        user_id=1,
        result={"requires_human_review": True, "crisis_override": False},
        risk_result={"risk_level": 1, "risk_score": float("nan")},
        assessment=assessment,
        needs_review=True,
    )

    assert result[0] is True  # 仍需人工复核
    assert result[3] == "failed"
    assert await _review_tasks(db_session) == []
