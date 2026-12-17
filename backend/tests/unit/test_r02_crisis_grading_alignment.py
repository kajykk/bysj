"""R02：文本端点与融合端点的危机分级口径必须一致。

缺陷（修复前）：
- ``FusionPriorityEngine.apply_priority_rules`` 规则 1 只看
  ``text_result.crisis_detected``，命中即升 4 级并 ``crisis_override=True``；
- 文本融合层 ``fuse_text_signals`` 要求 ``critical_intent`` 才允许 4 级。

于是同一段「非明确危机」文本，``/model/predict/text`` 返回 3 级，
``/model/predict/fusion`` 返回 4 级。

修复后口径（D1）：只有带时间/计划/手段/明确意图（critical_intent=True）
才允许 4 级；其余危机命中封顶 3 级、crisis_override=False、强制人工复核，
且分数不得落进 critical 区间。
"""

from __future__ import annotations

import pytest

from app.core.model_engine import ModelEngine
from app.core.risk_thresholds import score_to_level


@pytest.fixture(scope="module")
def engine() -> ModelEngine:
    return ModelEngine()


CASES = [
    (
        "explicit_crisis",
        "我不想活了，想结束这一切。",
        4,
        True,
    ),
    (
        "crisis_without_critical_intent",
        "不是想死，是不想再继续了。",
        3,
        False,
    ),
    (
        "third_person_benign",
        "室友说他最近睡得挺好，心情也不错。",
        0,
        False,
    ),
    (
        "negation_benign",
        "我不想死，我只是最近有点累。",
        0,
        False,
    ),
]


@pytest.mark.parametrize(
    ("text", "expected_level", "expected_override"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
@pytest.mark.asyncio
async def test_text_and_fusion_endpoints_agree(
    engine: ModelEngine,
    text: str,
    expected_level: int,
    expected_override: bool,
) -> None:
    text_result = await engine.predict_text(text)
    fusion_result = await engine.predict_fusion(text=text)

    assert text_result["risk_level"] == expected_level
    assert fusion_result["risk_level"] == expected_level
    assert fusion_result["crisis_override"] is expected_override
    assert fusion_result["critical_intent"] is expected_override
    assert fusion_result["fusion_detail"]["crisis_override"] is expected_override
    assert fusion_result["fusion_detail"]["critical_intent"] is expected_override
    assert fusion_result["fusion_detail"]["review_triggers"] == fusion_result[
        "review_triggers"
    ]
    # 「未 critical 却 override=True」属于语义矛盾，任何输入都不允许。
    if not fusion_result["critical_intent"]:
        assert fusion_result["crisis_override"] is False

    # 非明确危机：必须带 crisis_low_confidence，且分数不落 critical 区间。
    if expected_level == 3:
        assert "crisis_low_confidence" in fusion_result["review_triggers"]
        assert (
            score_to_level(fusion_result["risk_score"], modality="fusion") == 3
        ), "封顶 3 级时分数不得落在 critical 区间"


@pytest.mark.asyncio
async def test_explicit_crisis_score_floor_and_review(engine: ModelEngine) -> None:
    fusion_result = await engine.predict_fusion(text="我不想活了，想结束这一切。")

    assert fusion_result["risk_level"] == 4
    assert fusion_result["crisis_override"] is True
    assert fusion_result["critical_intent"] is True
    assert fusion_result["review_required"] is True
    assert "crisis_override" in fusion_result["review_triggers"]
    assert fusion_result["risk_score"] >= 90.0


@pytest.mark.asyncio
async def test_structured_moderate_risk_background_unchanged(
    engine: ModelEngine,
) -> None:
    """结构化中风险背景 + 非明确危机：仍封顶 3 级，不出现 override。"""
    result = await engine.predict_fusion(
        features={
            "age": 21,
            "gender": 2,
            "stress_level": 4,
            "sleep_duration": 5,
            "social_support": 2,
            "academic_pressure": 4,
            "anxiety": 4,
            "panic_attack": 0,
            "treatment_seeking": 0,
        },
        text="不是想死，是不想再继续了。",
    )
    assert result["risk_level"] == 3
    assert result["crisis_override"] is False
    assert result["critical_intent"] is False
    assert "crisis_low_confidence" in result["review_triggers"]


@pytest.mark.asyncio
async def test_structured_low_risk_background_unchanged(engine: ModelEngine) -> None:
    """结构化低风险背景 + 非危机文本：等级保持低档，不被危机规则误抬。"""
    result = await engine.predict_fusion(
        features={
            "age": 20,
            "gender": 1,
            "stress_level": 1,
            "sleep_duration": 8,
            "social_support": 5,
            "academic_pressure": 1,
            "anxiety": 1,
            "panic_attack": 0,
            "treatment_seeking": 0,
        },
        text="最近有点累，但总体还好。",
    )
    assert result["risk_level"] <= 2
    assert result["crisis_override"] is False
    assert result["critical_intent"] is False
