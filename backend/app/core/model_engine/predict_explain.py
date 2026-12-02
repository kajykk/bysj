"""预测结果解释（SHAP 因子）（W2-1c 2026-12-02，自 app/core/model_engine/predict.py 的 PredictMixin 按预测域拆出）。

拆分约定与守门见 docs/GATES_CONVENTION.md；组合门面为 app/core/model_engine/predict.py。"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.core.degradation import record_silent_degradation

logger = logging.getLogger(__name__)

class ExplainPredictMixin:
    """预测结果解释（SHAP 因子）。"""


    async def explain_prediction(self, features: dict[str, float | int], model_id: str) -> list[dict[str, Any]]:
        import numpy as np
        import pandas as pd

        model = await self._load_model_async(model_id)
        self._patch_simple_imputer(model)
        model_feature_names = list(getattr(model, "feature_names_in_", []))

        if model_feature_names:
            input_dict = self._build_structured_input(dict(features), model_feature_names, model)
            feature_df = pd.DataFrame(
                [{col: input_dict[col] for col in model_feature_names}],
                columns=model_feature_names,
            )
            try:
                factors = await asyncio.to_thread(self._compute_shap_factors, model, feature_df, model_feature_names)
                return factors
            except Exception as exc:
                # P1-E 修复：SHAP 计算失败回退到简单特征重要性，必须记录日志便于排查
                logger.warning("SHAP factors computation failed, falling back to simple: %s", exc)
                # P2-35：解释静默降级——响应里 importance 字段形态不变，用户/咨询师
                # 看到的"特征贡献"实为 |特征值| 而非 SHAP 值，无从分辨，必须计数。
                record_silent_degradation(
                    "core.model_engine.predict.shap_factors_fallback"
                )
                fallback: list[dict[str, Any]] = []
                for f in model_feature_names[:5]:
                    val = input_dict.get(f, 0)
                    try:
                        val = float(val)
                    except (ValueError, TypeError):
                        val = 0.0
                    fallback.append(
                        {
                            "feature": f,
                            "importance": round(abs(val), 4),
                            "direction": "positive" if val >= 0 else "negative",
                        }
                    )
                return fallback
        else:
            feature_array = np.array([[float(features.get(f, 0)) for f in self.feature_order]])
            try:
                factors = await asyncio.to_thread(
                    self._compute_shap_factors_array,
                    model,
                    feature_array,
                    self.feature_order,
                )
                return factors
            except Exception as exc:
                # P1-E 修复：SHAP 计算失败回退到简单特征重要性，必须记录日志便于排查
                logger.warning(
                    "SHAP factors array computation failed, falling back to simple: %s",
                    exc,
                )
                # P2-35：同 shap_factors_fallback——数组路径（无 model_feature_names
                # 时的 feature_order 分支）的解释降级同样不可见，必须计数。
                record_silent_degradation(
                    "core.model_engine.predict.shap_factors_array_fallback"
                )
                fallback: list[dict[str, Any]] = []
                for f in self.feature_order[:5]:
                    val = float(features.get(f, 0))
                    fallback.append(
                        {
                            "feature": f,
                            "importance": round(abs(val), 4),
                            "direction": "positive" if val >= 0 else "negative",
                        }
                    )
                return fallback
