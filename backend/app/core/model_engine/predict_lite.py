"""Lite 轻量模型预测与校准（含 NonFiniteLiteProbabilityError）（W2-1c 2026-12-02，自 app/core/model_engine/predict.py 的 PredictMixin 按预测域拆出）。

拆分约定与守门见 docs/GATES_CONVENTION.md；组合门面为 app/core/model_engine/predict.py。"""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

from app.core.config import settings
from app.core.degradation import record_silent_degradation
from app.core.feature_maps import LITE_FEATURE_ORDER

logger = logging.getLogger(__name__)

class NonFiniteLiteProbabilityError(ValueError):
    """lite 模型**加载成功但产出非有限概率**（NaN / ±Inf）。

    AUDIT-2026-10-08 (P0-5)：单列一个异常类型，而不是复用通用的
    ``NonFiniteRiskScoreError``，是为了让 ``predict_lite`` 的 ``except`` 能
    区分两种本质不同的失效：

    - 模型文件缺失 / 加载失败 → 查部署与产物
    - 模型加载成功但产出 NaN   → 查特征分布漂移、scaler 状态、模型权重

    改前两者都被同一个 ``except Exception`` 吞掉并统一报成
    "lite_model_unavailable"，前者会把排查引向错误方向。

    继承 ``ValueError`` 而非 ``ModelException``：它表示**推理期数值失效**而非
    服务不可用，降级到 anxiety_only 是恰当处置，不需要 5xx。
    """

class LitePredictMixin:
    """Lite 轻量模型预测与校准（含 NonFiniteLiteProbabilityError）。"""


    async def predict_lite(
        self,
        gad7_score: float,
        audio_transcript: str,
        age: float | None = None,
        gender: int | None = None,
        cgpa: float | None = None,
    ) -> dict[str, Any]:
        import numpy as np

        # LiteFeatureExtractor 定义在 model_engine.inference, 此处延迟导入保持原结构
        from app.core.model_engine.inference import LiteFeatureExtractor

        async with self._timed_async("predict", "lite"):
            length = len(audio_transcript)
            chinese_c = sum(1 for c in audio_transcript if "\u4e00" <= c <= "\u9fff")
            chinese_r = chinese_c / max(length, 1)

            if length < settings.route_lite_min_text_length:
                logger.warning(
                    "Lite model: text too short (%d chars), falling back to anxiety_only",
                    length,
                )
                self._incr_fallback()
                return self._anxiety_only_fallback(gad7_score)

            extractor = LiteFeatureExtractor()
            kw = extractor.extract(audio_transcript)

            feature_dict: dict[str, float] = {
                "gad7_score": gad7_score,
                "total_keywords": float(kw["total_keywords"]),
                "unique_categories": float(kw["unique_categories"]),
                "age": age if age is not None else 25.0,
                "gender": float(gender if gender is not None else 1),
                "cgpa": cgpa if cgpa is not None else 3.1,
                "text_length": float(length),
                "chinese_ratio": round(chinese_r, 4),
            }

            for cat in LiteFeatureExtractor.KEYWORD_CATEGORIES:
                feature_dict[f"kw_{cat}"] = float(kw["keyword_counts"].get(cat, 0))

            if chinese_r < 0.30:
                feature_dict["text_quality_flag"] = 1.0
            else:
                feature_dict["text_quality_flag"] = 2.0

            feature_dict["coverage_density"] = kw["total_keywords"] / max(length, 1) * 100

            try:
                model = await self._load_model_async("mmpsy_lite_model")
                scaler = await self._load_model_async("mmpsy_lite_scaler")

                feature_array = np.array(
                    [[feature_dict.get(f, 0.0) for f in LITE_FEATURE_ORDER]],
                    dtype=float,
                )
                scaled = await asyncio.to_thread(scaler.transform, feature_array)
                proba = await asyncio.to_thread(model.predict_proba, scaled)
                probability = float(proba[0][1])

                # AUDIT-2026-10-08 (P0-5)：`_apply_lite_calibration` 里的 np.clip
                # 对 NaN **无效**（clip 保留 NaN），所以校准层不会拦住它。
                # 改前唯一的拦截点是下游 `_score_to_level` 抛 NonFiniteRiskScoreError，
                # 而那正好被下面的 `except Exception` 捕获 → 回落 anxiety_only，
                # 并把 fallback_reason 谎报成 "lite_model_unavailable_or_text_insufficient"。
                # 实测确认：假模型 predict_proba → NaN 时，日志出现
                #   "Lite model unavailable: ...不是有限数值（nan）...falling back"
                # 排查时会被误导去查模型文件，而真实原因是模型**加载成功但产出非有限**。
                # 这里提前显式拦截，让 reason 如实反映失效来源。
                if not math.isfinite(probability):
                    raise NonFiniteLiteProbabilityError(f"lite 模型产出非有限概率 probability={probability!r}")

                probability, probability_calibrated = await self._apply_lite_calibration(probability)
                threshold = (
                    settings.lite_calibrated_decision_threshold
                    if probability_calibrated
                    else settings.lite_decision_threshold
                )
                prediction = 1 if probability >= threshold else 0
                risk_score = round(probability * 100, 2)
                risk_level = self._score_to_level(risk_score)

                safety = self._check_crisis_safety(audio_transcript)
                if safety["crisis_override"] and risk_level < 4:
                    risk_level = 4

                return {
                    "prediction": prediction,
                    "probability": round(probability, 4),
                    "probability_calibrated": probability_calibrated,
                    "risk_score": risk_score,
                    "risk_level": risk_level,
                    "model_used": "mmpsy_lite_model",
                    "model_version": "v1.25",
                    "model_family": "lite",
                    "fallback_used": False,
                    "crisis_override": safety["crisis_override"],
                    "safety_flags": safety["safety_flags"],
                    "requires_human_review": safety["requires_human_review"],
                    "crisis_keywords_matched": safety["crisis_keywords_matched"],
                }

            except NonFiniteLiteProbabilityError as exc:
                # AUDIT-2026-10-08 (P0-5)：模型加载成功但产出非有限 —— 与
                # 「模型不可用」分开报，否则排查会被引向模型文件/部署，
                # 而真实原因是特征分布或权重异常。降级处置相同（anxiety_only）。
                logger.error("Lite model produced non-finite probability: %s", exc)
                self._incr_fallback()
                result = self._anxiety_only_fallback(gad7_score)
                result["fallback_reason"] = f"lite_model_non_finite_output: {exc}"
                return result

            except Exception as exc:
                logger.warning("Lite model unavailable: %s, falling back to anxiety_only", exc)
                self._incr_fallback()
                result = self._anxiety_only_fallback(gad7_score)
                result["fallback_reason"] = f"lite_model_unavailable: {exc}"
                return result


    async def _apply_lite_calibration(self, probability: float) -> tuple[float, bool]:
        """v1.27: 对 lite LR 原始概率应用校准层 (产物缺失时行为不变).

        校准器为冻结 v1.25 模型的后处理 (Platt/Isotonic, 见
        scripts/modeling/v1_27/01_calibrate_lite_lr.py):
        - LogisticRegression (Platt): 对 logit(p) 做 1 维 LR 映射
        - IsotonicRegression: 单调阶梯映射

        Returns:
            (校准后概率, 是否实际应用了校准)
        """
        import numpy as np

        if not settings.lite_calibration_enabled:
            return probability, False
        try:
            calibrator = await self._load_model_async("mmpsy_lite_calibrator")
        except Exception as exc:
            logger.debug("lite calibrator unavailable (raw prob kept): %s", exc)
            # P2-35：校准产物缺失/被禁用时保底返回未校准概率，响应里的
            # probability_calibrated=False 与「校准未启用」同形，排查时无法区分
            # 开关关掉还是产物加载失败，故单独计数。
            record_silent_degradation(
                "core.model_engine.predict.lite_calibrator_unavailable"
            )
            return probability, False

        # sklearn.isotonic 顶层导入较重, 与 predict_lite 的延迟导入约定一致
        from sklearn.isotonic import IsotonicRegression

        p = float(np.clip(probability, 1e-6, 1 - 1e-6))
        try:
            if isinstance(calibrator, IsotonicRegression):
                calibrated = float(np.asarray(calibrator.predict([p]), dtype=float)[0])
            else:
                # Platt: LogisticRegression 拟合于 logit(p) (v1.27 脚本约定)
                logit = float(np.log(p / (1 - p)))
                calibrated = float(calibrator.predict_proba(np.array([[logit]]))[0][1])
        except Exception as exc:
            # 校准器存在但执行失败: 保底返回 raw 概率, 不降级整条预测
            logger.warning("lite calibration apply failed (raw prob kept): %s", exc)
            # P2-35：与上一种同为「分数看似有效实则未校准」，但成因不同
            # （产物在、执行炸），分开计数才能定位到是产物问题还是模型接口问题。
            record_silent_degradation(
                "core.model_engine.predict.lite_calibration_apply_failed"
            )
            return probability, False
        return float(np.clip(calibrated, 0.0, 1.0)), True
