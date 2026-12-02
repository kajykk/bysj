"""核心预测层 (PD 层).

本模块从 `app.core.model_engine` 拆分而来 (T-P2-001 PHASE_2 结构性优化,
model_engine 包结构化拆分时整体迁入 `app.core.model_engine.predict`,
其中 `predict_fusion` 进一步拆分至 `app.core.model_engine.fusion`),
承担 ModelEngine 的所有 ML 预测主流程职责:

- 结构化预测 (`predict_structured`) 及其 v1.21 / v1.23 实验路径与 v1.24 adapter
- 文本预测 (`predict_text`) 及其 ML / BERT 子路径
- Lite 预测 (`predict_lite`)
- 生理预测 (`predict_physiological`) 及其同步推理实现
- SHAP 解释入口 (`explain_prediction`)

通过 Mixin 多继承模式装配到 ModelEngine:

    class ModelEngine(..., PredictMixin, ...):
        ...

依赖关系 (装配后由对应 Mixin / ModelEngine 主体提供):
- `self._load_model_async` / `self._load_adapter_async`  → LoadingMixin
- `self._timed_async` / `self._patch_simple_imputer`     → LoadingMixin / InferenceMixin
- `self._route_structured` / `self._update_structured_monitoring` → InferenceMixin
- `self._build_structured_input` / `self.feature_order`  → InferenceMixin / ModelEngine.__init__
- `self._incr_counter` / `self._incr_fallback`           → InferenceMixin
- `self._score_to_level` / `self._check_crisis_safety`   → RiskMixin
- `self._build_intervention_plan` / `self._level_to_severity` → RiskMixin
- `self._compute_shap_factors` / `self._compute_shap_factors_array` → RiskMixin
- `self._structured_heuristic_fallback` / `self._text_heuristic_fallback` → FallbackMixin
- `self._anxiety_only_fallback` / `self._physiological_heuristic_fallback` → FallbackMixin
- `self.crisis_detector` / `self.text_analyzer`         → ModelEngine.__init__
- `LiteFeatureExtractor`                                  → 延迟导入自 model_engine.inference

向后兼容: 仅需 `from app.core.model_engine import model_engine` 即可继续使用,
本模块对调用方完全透明.

[W2-1c 2026-12-02] PredictMixin 16 方法按预测域拆至同包 5 个 Mixin 基类
（predict_{structured,text,lite,physiological,explain}.py），本门面以多继承组合还原同名类，
方法体零内容修改；_CONFIDENCE_* 常量与 NonFiniteLiteProbabilityError 跟随主消费者并在
此处 re-export 兼容既有引用。拆分约定与守门见 docs/GATES_CONVENTION.md。"""

from __future__ import annotations

from app.core.model_engine.predict_explain import ExplainPredictMixin
from app.core.model_engine.predict_lite import LitePredictMixin, NonFiniteLiteProbabilityError
from app.core.model_engine.predict_physiological import PhysiologicalPredictMixin
from app.core.model_engine.predict_structured import (
    _CONFIDENCE_BASE,
    _CONFIDENCE_COVERAGE_TARGET,
    _CONFIDENCE_FALLBACK_FACTOR,
    _CONFIDENCE_MAXIMUM_PENALTY,
    _CONFIDENCE_MINIMUM,
    _CONFIDENCE_MINIMUM_COVERAGE,
    _CONFIDENCE_MISSING_FIELD_PENALTY,
    _CONFIDENCE_PROBABILITY_WEIGHT,
    _CONFIDENCE_QUALITY_FACTORS,
    StructuredPredictMixin,
)
from app.core.model_engine.predict_text import TextPredictMixin

__all__ = [
    "NonFiniteLiteProbabilityError",
    "PredictMixin",
    "_CONFIDENCE_BASE",
    "_CONFIDENCE_COVERAGE_TARGET",
    "_CONFIDENCE_FALLBACK_FACTOR",
    "_CONFIDENCE_MAXIMUM_PENALTY",
    "_CONFIDENCE_MINIMUM",
    "_CONFIDENCE_MINIMUM_COVERAGE",
    "_CONFIDENCE_MISSING_FIELD_PENALTY",
    "_CONFIDENCE_PROBABILITY_WEIGHT",
    "_CONFIDENCE_QUALITY_FACTORS",
]


class PredictMixin(
    StructuredPredictMixin, TextPredictMixin, LitePredictMixin, PhysiologicalPredictMixin, ExplainPredictMixin,
):
    """核心预测方法集合."""
    """"""
    """这些方法通过 Mixin 装配到 ModelEngine, 依赖 ModelEngine 主体及其他 Mixin"""
    """提供的实例方法 (详见模块 docstring 中的依赖关系说明)."""
