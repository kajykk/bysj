from __future__ import annotations

from typing import Any

from app.core.confidence import is_low_confidence_high_risk
from app.core.risk_thresholds import MODALITY_RISK_THRESHOLDS

# R02：非明确危机封顶等级与融合阈值（与 text_fusion 的 D1 口径一致）。
_NON_CRITICAL_CRISIS_LEVEL: int = 3
_CRITICAL_LEVEL: int = 4
# critical 等级的分数下限沿用既有行为；仅明确危机（critical_intent=True）可用。
_CRITICAL_SCORE_FLOOR: float = 90.0
# 封顶 3 时若需要抬分，只抬到融合 high 档，绝不进入 critical 区间。
_FUSION_HIGH_SCORE: float = float(MODALITY_RISK_THRESHOLDS["fusion"]["high"])


def _resolve_critical_intent(text_result: dict[str, Any]) -> bool:
    """解析文本结果是否带时间/计划/手段/明确意图（D1 口径）。

    优先读 ``critical_intent``；字段缺失时按 ``requires_corroboration`` 取反，
    与 ``text_fusion.fuse_text_signals`` 完全一致。两者都缺失时保守取 False
    —— 绝不能在证据不足时默认允许 4 级。
    """
    value = text_result.get("critical_intent")
    if value is not None:
        return bool(value)
    requires_corroboration = text_result.get("requires_corroboration")
    if requires_corroboration is None:
        return False
    return not bool(requires_corroboration)


class FusionPriorityEngine:
    """融合模型优先级规则引擎。

    规则优先级（从高到低）：
    1. 文本危机表达 -> 明确意图（critical_intent）升 critical；
       非明确危机封顶 3 级并强制人工复核（与文本融合层同口径）
    2. 多模型一致高风险 -> 提升等级
    3. 模型分歧 -> 标记复核
    4. 低置信度 -> 降低权重
    """

    def apply_priority_rules(
        self,
        structured_result: dict[str, Any] | None,
        text_result: dict[str, Any] | None,
        physio_result: dict[str, Any] | None,
        base_fused_score: float,
        base_risk_level: int,
    ) -> dict[str, Any]:
        """应用优先级规则，返回调整后的结果和复核标记。"""

        review_required = False
        review_triggers: list[str] = []
        crisis_override = False
        critical_intent = False

        # 规则 1: 文本危机表达优先级最高，但必须按 critical_intent 分流。
        # R02：修复「同一段非明确危机文本，文本端点 3 级、融合端点 4 级」的口径分裂。
        # 只有带时间/计划/手段/明确意图（critical_intent=True）才允许 critical；
        # 否则与文本层一致：封顶 3 级、crisis_override=False、强制人工复核。
        if text_result and text_result.get("crisis_detected"):
            critical_intent = _resolve_critical_intent(text_result)
            review_required = True
            if critical_intent:
                base_risk_level = _CRITICAL_LEVEL  # critical
                base_fused_score = max(base_fused_score, _CRITICAL_SCORE_FLOOR)
                crisis_override = True
                review_triggers.append("crisis_override")
            else:
                # 封顶 3：min(3, max(base, 3))。分数只抬到 high 档以内，
                # 避免出现「等级 3 但分数落在 critical 区间」的自相矛盾。
                base_risk_level = min(
                    _NON_CRITICAL_CRISIS_LEVEL,
                    max(base_risk_level, _NON_CRITICAL_CRISIS_LEVEL),
                )
                base_fused_score = max(base_fused_score, _FUSION_HIGH_SCORE)
                review_triggers.extend(["crisis_detected", "crisis_low_confidence"])

        # 规则 2: 多模型一致高风险时提升等级
        high_risk_count = 0
        for result in [structured_result, text_result, physio_result]:
            # L-24 修复：显式 None 检查，避免 0/0.0 等 falsy 值被误判
            _risk_level = result.get("risk_level") if result else None
            if _risk_level is not None and _risk_level >= 3:
                high_risk_count += 1
        if high_risk_count >= 2 and base_risk_level < 3:
            base_risk_level = 3  # high
            base_fused_score = max(base_fused_score, 65.0)

        # 规则 3: 单个模型 high，其他 low -> 标记复核
        if high_risk_count == 1:
            review_required = True
            review_triggers.append("single_modality_high_risk")

        # 规则 4: 模型分歧 (>40 分)
        scores = []
        for result in [structured_result, text_result, physio_result]:
            if result:
                # L-24 修复：显式 None 检查，避免 0.0 风险分数被替换为 0
                _score = result.get("risk_score")
                scores.append(_score if _score is not None else 0.0)
        if scores:
            score_range = max(scores) - min(scores)
            if score_range > 40:
                review_required = True
                review_triggers.append(f"model_disagreement_{int(score_range)}_points")

        # 规则 5: 低置信度 + 高风险
        for modality, result in [
            ("structured", structured_result),
            ("text", text_result),
            ("physiological", physio_result),
        ]:
            if result:
                confidence = result.get("confidence", 1.0)
                risk_level = result.get("risk_level", 0)
                # AUDIT-2026-10-04 (P2-2 核查): 阈值抽到 app.core.confidence, 行为等价
                if is_low_confidence_high_risk(confidence, risk_level):
                    review_required = True
                    review_triggers.append(f"low_confidence_high_risk_{modality}")

        return {
            "risk_score": round(base_fused_score, 2),
            "risk_level": base_risk_level,
            "review_required": review_required,
            "review_triggers": review_triggers,
            "crisis_override": crisis_override,
            # 与最终等级语义绑定：critical_intent=False 时 crisis_override 必为 False。
            "critical_intent": critical_intent,
        }
