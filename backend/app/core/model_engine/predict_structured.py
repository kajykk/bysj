"""结构化预测主流程与 v1.21/v1.23 实验路径、adapter 路由（置信度常量组）（W2-1c 2026-12-02，自 app/core/model_engine/predict.py 的 PredictMixin 按预测域拆出）。

拆分约定与守门见 docs/GATES_CONVENTION.md；组合门面为 app/core/model_engine/predict.py。"""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

from app.core.config import settings
from app.core.degradation import record_silent_degradation
from app.core.exceptions import ModelException
from app.core.feature_maps import DEFAULTS as _DEFAULTS
from app.core.model_registry import get_model_info
from app.core.risk_thresholds import get_structured_threshold_source, get_structured_thresholds

logger = logging.getLogger(__name__)

# 标定依据：现有预测置信度与数据质量回归契约（数值保持不变）。
_CONFIDENCE_BASE = 0.5
_CONFIDENCE_PROBABILITY_WEIGHT = 0.3
_CONFIDENCE_FALLBACK_FACTOR = 0.7
_CONFIDENCE_COVERAGE_TARGET = 0.9
_CONFIDENCE_MINIMUM_COVERAGE = 0.3
_CONFIDENCE_QUALITY_FACTORS = {"complete": 1.0, "partial": 0.85, "poor": 0.6}
_CONFIDENCE_MINIMUM = 0.2
_CONFIDENCE_MISSING_FIELD_PENALTY = 0.1
_CONFIDENCE_MAXIMUM_PENALTY = 0.3

class StructuredPredictMixin:
    """结构化预测主流程与 v1.21/v1.23 实验路径、adapter 路由（置信度常量组）。"""


    async def predict_structured(self, features: dict[str, float | int | str | bool]) -> dict[str, Any]:
        import numpy as np
        import pandas as pd

        async with self._timed_async("predict", "structured"):
            raw: dict[str, Any] = dict(features)

            routing_info, routed_result = self._route_structured(raw)
            if routed_result is not None:
                if routed_result == "lite":
                    gad7 = raw.get("gad7_score", None)
                    transcript = raw.get("audio_transcript") or raw.get("text", "")
                    lite_result = await self.predict_lite(
                        gad7_score=float(gad7),
                        audio_transcript=str(transcript),
                        age=float(raw.get("age", 25)),
                        gender=int(raw.get("gender", 1)),
                        cgpa=float(raw.get("cgpa", 3.1)),
                    )
                    lite_result["routing_info"] = routing_info
                    lite_result["thresholds"] = get_structured_thresholds()
                    lite_result["threshold_source"] = get_structured_threshold_source(
                        fallback=bool(lite_result.get("fallback_used", False))
                    )
                    return lite_result
                elif routed_result == "anxiety_only":
                    gad7 = raw.get("gad7_score", None)
                    fb = self._anxiety_only_fallback(float(gad7))
                    fb["routing_info"] = routing_info
                    fb["thresholds"] = get_structured_thresholds()
                    fb["threshold_source"] = get_structured_threshold_source(
                        fallback=True
                    )
                    return fb
                else:
                    return {
                        "prediction": None,
                        "probability": None,
                        "risk_score": None,
                        "risk_level": None,
                        "model_used": None,
                        "model_version": None,
                        "fallback_used": True,
                        "fallback_reason": "insufficient_information",
                        "routing_info": routing_info,
                        "warning": "信息不足以评估风险，请提供 GAD-7 评分或结构化特征",
                        "thresholds": get_structured_thresholds(),
                        "threshold_source": get_structured_threshold_source(
                            fallback=True
                        ),
                    }

            model = None
            model_used = "structured_logistic_regression_quick"
            model_version = "v1.20"
            fallback_used = False
            fallback_reason = None

            force_fallback = getattr(settings, "structured_model_mode", "primary") == "fallback"

            if force_fallback:
                fallback_reason = "forced_by_config: STRUCTURED_MODEL_MODE=fallback"
                logger.warning("Structured model forced to fallback by config")

            # S-02: 根据 structured_default_model 配置选择默认结构化模型
            # v1.23 (config 当前默认值): structured_v1.23_external_lr (Pipeline,
            #   自带 preprocessor, 无需单独 scaler)
            # v1.20: structured_logistic_regression_quick + structured_scaler_v1.20
            #   （需单独 scaler；本分支的 scaler 缺失 except 在当前交付形态下
            #   不可达——默认配置为 v1.23 时不进本分支，且 models/*.pkl 按
            #   .gitignore 有意不入库、主模型恒加载失败，model 保持 None；
            #   裁定与解锁条件见 P2_13 审计「一之二十二」）
            default_model_version = settings.structured_default_model
            if default_model_version == "v1.23":
                primary_model_id = "structured_v1.23_external_lr"
                primary_model_used = "structured_v1.23_external_lr"
                primary_model_version = "v1.23"
                primary_needs_scaler = False  # v1.23 是 Pipeline, 自带 preprocessor
            else:
                primary_model_id = "structured_logistic_regression_quick"
                primary_model_used = "structured_logistic_regression_quick"
                primary_model_version = "v1.20"
                primary_needs_scaler = True

            if not force_fallback:
                try:
                    model = await self._load_model_async(primary_model_id)
                    self._patch_simple_imputer(model)
                    model_used = primary_model_used
                    model_version = primary_model_version
                except (FileNotFoundError, ValueError) as exc:
                    fallback_reason = f"model_load_failed: {exc}"
                    logger.warning(
                        "Structured model not available, using heuristic fallback: %s",
                        exc,
                    )

            structured_scaler = None
            if model is not None and primary_needs_scaler:
                try:
                    structured_scaler = await self._load_model_async("structured_scaler_v1.20")
                except (FileNotFoundError, ValueError) as exc:
                    logger.warning(
                        "Structured scaler not available, proceeding without scaling: %s",
                        exc,
                    )

            input_adjustments: dict[str, Any] = {}
            if model is not None:
                model_feature_names = list(getattr(model, "feature_names_in_", []))
                if model_feature_names:
                    input_dict = self._build_structured_input(
                        raw,
                        model_feature_names,
                        model,
                        degradation=input_adjustments,
                    )
                    feature_df = pd.DataFrame(
                        [{col: input_dict[col] for col in model_feature_names}],
                        columns=model_feature_names,
                    )
                    if structured_scaler is not None:
                        feature_scaled = await asyncio.to_thread(structured_scaler.transform, feature_df)
                    else:
                        # S-02 修复: v1.23 是 Pipeline (ColumnTransformer + LogisticRegression),
                        # 需要 DataFrame 而非 numpy array (ColumnTransformer 用字符串列名选列).
                        # sklearn LogisticRegression 也接受 DataFrame, 所以统一传 feature_df.
                        feature_scaled = feature_df
                else:
                    feature_array = np.array([[float(raw.get(k, 0)) for k in self.feature_order]])
                    if structured_scaler is not None:
                        feature_scaled = await asyncio.to_thread(structured_scaler.transform, feature_array)
                    else:
                        feature_scaled = feature_array
                prediction = await asyncio.to_thread(model.predict, feature_scaled)
                prediction = int(prediction[0])
                proba = await asyncio.to_thread(model.predict_proba, feature_scaled)
                probability = float(proba[0][1])

                # AUDIT-2026-10-08 (P0-5)：改前本路径靠下游 `_score_to_level` 的
                # `ensure_finite_score` 抛错兜底（fail-closed，方向正确），但代价是
                # 整个请求 500 —— 模型算不出来时用户什么都拿不到，而启发式本来
                # 可以给出可用结果。实测确认：假模型 predict_proba → NaN 时改前
                # 抛 NonFiniteRiskScoreError，响应中断。
                # 改为与 physiological（L760-778 已有的成熟范式）一致：
                # 先拦非有限 → 回退启发式 → 启发式也失败才显式抛错。
                if not math.isfinite(probability):
                    reason = f"结构化模型产出非有限概率 probability={probability!r}，回退启发式"
                    logger.error("predict_structured: %s (model=%s)", reason, model_used)
                    self._incr_fallback()
                    risk_score, probability, prediction = self._structured_heuristic_fallback(raw)
                    if not math.isfinite(risk_score):
                        raise ModelException(
                            "NON_FINITE_SCORE",
                            "结构化模型与启发式均无法产出有限风险分数，拒绝返回『无风险』判定。",
                        )
                    model_used = "structured_heuristic_fallback"
                    fallback_used = True
                    fallback_reason = reason
                else:
                    risk_score = round(probability * 100, 2)
            else:
                model_used = "structured_heuristic_fallback"
                fallback_used = True
                self._incr_fallback()
                risk_score, probability, prediction = self._structured_heuristic_fallback(raw)

            missing_fields: list[str] = []
            for field in self.feature_order:
                if field not in raw or raw[field] is None or raw[field] == "":
                    missing_fields.append(field)

            confidence_penalty = min(
                len(missing_fields) * _CONFIDENCE_MISSING_FIELD_PENALTY,
                _CONFIDENCE_MAXIMUM_PENALTY,
            )

            if len(missing_fields) == 0:
                quality_level = "complete"
            elif len(missing_fields) <= 2:
                quality_level = "partial"
            else:
                quality_level = "poor"

            risk_level = self._score_to_level(risk_score, modality="structured")

            prob_extremity = abs(probability - 0.5) * 2
            base_confidence = _CONFIDENCE_BASE + prob_extremity * _CONFIDENCE_PROBABILITY_WEIGHT
            if fallback_used:
                base_confidence *= _CONFIDENCE_FALLBACK_FACTOR
            f_coverage = routing_info["feature_coverage_ratio"]
            coverage_factor = (
                min(f_coverage / _CONFIDENCE_COVERAGE_TARGET, 1.0) if f_coverage > 0 else _CONFIDENCE_MINIMUM_COVERAGE
            )
            quality_factor = _CONFIDENCE_QUALITY_FACTORS.get(quality_level, 0.6)
            confidence = round(base_confidence * coverage_factor * quality_factor, 3)
            confidence = max(_CONFIDENCE_MINIMUM, min(1.0, confidence))

            result: dict[str, Any] = {
                "prediction": prediction,
                "probability": round(probability, 4),
                "risk_score": risk_score,
                "risk_level": risk_level,
                "model_used": model_used,
                "model_version": model_version,
                "fallback_used": fallback_used,
                "confidence": confidence,
                "data_quality": {
                    "missing_fields": missing_fields,
                    "confidence_penalty": round(confidence_penalty, 2),
                    "quality_level": quality_level,
                },
                # 显式区分「用户填 0」与「未填→中性 0」，并留痕输入域钳制/归一。
                "input_adjustments": input_adjustments,
                "defaulted_missing_fields": input_adjustments.get(
                    "defaulted_missing_fields", []
                ),
                # 阈值随响应下发：数值唯一来源 risk_thresholds.py，前端不再保存副本。
                "thresholds": get_structured_thresholds(),
                "threshold_source": get_structured_threshold_source(
                    fallback=fallback_used
                ),
            }
            if fallback_reason:
                result["fallback_reason"] = fallback_reason

            # PERF-P0-002 修复: v121 和 v123 独立无依赖, 并行执行减少串行等待
            # v121 加载 structured_v1.21_binary_lr + scaler, 返回 experimental_real_*
            # v123 加载 structured_v1.23_external_lr, 返回 experimental_external_*
            # 两者返回字段不冲突, 可安全并行; 内部 asyncio.to_thread 推理可真正并发
            # adapter 依赖 v123 的 experimental_external_score, 必须在 v123 完成后执行
            #
            # RES-P1-001 修复: 实验路径开关
            # structured_experimental_enabled=True (默认): 执行 3 路实验性推理, 提供对比数据
            # structured_experimental_enabled=False: 跳过实验路径, 减少 CPU 放大 4 倍 (生产环境可选关闭)
            # 关闭时 experimental_*/adapter 字段保持 None, 前端不显示实验对比卡片
            if settings.structured_experimental_enabled:
                v121_result, v123_result = await asyncio.gather(
                    self._run_experimental_v121(raw, risk_score),
                    self._run_experimental_v123(raw, risk_score),
                )
                result.update(v121_result)
                result.update(v123_result)
                result.update(
                    await self._run_adapter(
                        risk_score,
                        fallback_used,
                        result.get("experimental_external_score"),
                    )
                )
            else:
                # 实验路径关闭: 填充 None 占位字段, 保持响应结构一致
                result.update(
                    {
                        "experimental_real_score": None,
                        "experimental_real_level": None,
                        "experimental_real_probability": None,
                        "experimental_real_model": None,
                        "experimental_external_score": None,
                        "experimental_external_level": None,
                        "experimental_external_model": None,
                        "experimental_external_available": False,
                        "experimental_external_delta": None,
                        "adjusted_score": None,
                        "adjusted_delta": None,
                        "adjusted_safe_label": None,
                        "adapter_available": False,
                        "adapter_version": None,
                        "v123_raw_score": None,
                    }
                )
                logger.debug("experimental path skipped (structured_experimental_enabled=False)")

            self._update_structured_monitoring(
                risk_score,
                risk_level,
                fallback_used,
                result.get("experimental_real_score"),
                result.get("experimental_real_model"),
                result.get("experimental_external_available"),
                result.get("experimental_external_score"),
                quality_level,
            )

            # routing_info 在加载模型前生成；此处以真实执行结果覆写，避免
            # 「选中 v1.20 / 实际 v1.23」或降级后仍标主模型。
            routing_info["selected_model_id"] = model_used
            result["routing_info"] = routing_info

            return result


    async def _run_experimental_v121(self, raw: dict[str, Any], default_score: float) -> dict[str, Any]:
        import numpy as np

        experimental_real_score = None
        experimental_real_level = None
        experimental_real_model = None
        experimental_real_probability = None

        v1_21_info = get_model_info("structured_v1.21_binary_lr")
        if v1_21_info is not None and v1_21_info.lifecycle != "deprecated":
            try:
                exp_model = await self._load_model_async("structured_v1.21_binary_lr")
                exp_scaler = await self._load_model_async("structured_v1.21_scaler")
                exp_feature_order = [
                    "age",
                    "gender",
                    "study_year",
                    "cgpa",
                    "stress_level",
                    "sleep_duration",
                    "social_support",
                    "financial_pressure",
                    "family_history",
                    "academic_pressure",
                    "exercise_frequency",
                    "anxiety",
                    "panic_attack",
                    "treatment_seeking",
                ]
                exp_values = []
                for feat in exp_feature_order:
                    val = raw.get(feat, _DEFAULTS.get(feat, 0))
                    exp_values.append(float(val) if val is not None else 0.0)
                exp_array = np.array([exp_values], dtype=float)
                try:
                    exp_scaled = await asyncio.to_thread(exp_scaler.transform, exp_array)
                except Exception as exc:
                    # P1-E 修复：scaler.transform 失败时回退到未缩放数据，但必须记录日志便于排查
                    logger.warning("exp_scaler.transform failed, using unscaled data: %s", exc)
                    # P2-35：实验路径拿未缩放特征算分——分数看似有效实则失真，
                    # 响应里没有任何标识能让消费者看出这次对照失效，必须计数。
                    record_silent_degradation(
                        "core.model_engine.predict.experimental_v121_scaler_fallback"
                    )
                    exp_scaled = exp_array
                exp_proba = await asyncio.to_thread(exp_model.predict_proba, exp_scaled)
                experimental_real_probability = float(exp_proba[0][1])
                # AUDIT-2026-10-08 (P0-5 补)：影子路径同样要拦非有限值。
                # 实测（假模型 predict_proba → NaN）：v1.23 路径下 _score_to_level
                # 会在赋分之后抛 NonFiniteRiskScoreError，被下方 `except Exception`
                # 吞掉，日志谎报成 "LR unavailable"（与已修的 lite 路径同一类误导），
                # 而 experimental_*_score **已被赋值为 NaN**，再经 result.update()
                # 进入响应体 —— NaN 不是合法 JSON（allow_nan=False 时 json.dumps
                # 直接抛错），会让严格客户端解析失败。
                # 本路径只做对照评测、不参与主判定，故处置为「本路作废」：
                # 保持 None / model=None，且日志如实说明是产出非有限而非模型缺失。
                if not math.isfinite(experimental_real_probability):
                    logger.error(
                        "v1.22 experimental real binary LR 产出非有限概率 %r，"
                        "本路对照结果作废（不影响主判定），请查特征分布与模型权重",
                        experimental_real_probability,
                    )
                else:
                    experimental_real_score = round(experimental_real_probability * 100, 2)
                    experimental_real_level = self._score_to_level(experimental_real_score, modality="structured")
                    experimental_real_model = "structured_v1.21_binary_lr"
                    logger.info(
                        "v1.22 experimental path: score=%.2f level=%d (default_score=%.2f)",
                        experimental_real_score,
                        experimental_real_level,
                        default_score,
                    )
            except Exception as exc:
                logger.warning("v1.22 experimental real binary LR unavailable: %s", exc)
        else:
            logger.debug("v1.21 binary LR deprecated — skipping experimental path")

        return {
            "experimental_real_score": experimental_real_score,
            "experimental_real_level": experimental_real_level,
            "experimental_real_probability": experimental_real_probability,
            "experimental_real_model": experimental_real_model,
        }


    async def _run_experimental_v123(self, raw: dict[str, Any], default_score: float) -> dict[str, Any]:
        experimental_external_score = None
        experimental_external_level = None
        experimental_external_model = None
        experimental_external_available = False

        try:
            ext_model = await self._load_model_async("structured_v1.23_external_lr")
            self._patch_simple_imputer(ext_model)
            ext_feature_order = [
                "age",
                "gender",
                "cgpa",
                "stress_level",
                "sleep_duration",
                "social_support",
                "financial_pressure",
                "family_history",
                "academic_pressure",
                "exercise_frequency",
                "anxiety",
                "panic_attack",
            ]
            ext_values = []
            for feat in ext_feature_order:
                val = raw.get(feat, _DEFAULTS.get(feat, 0))
                ext_values.append(float(val) if val is not None else 0.0)
            # S-02 修复：v1.23 model.pkl 是 Pipeline(ColumnTransformer + LogisticRegression)，
            # ColumnTransformer 用字符串列名选择列，必须传 DataFrame 而非 numpy array。
            # 旧代码传 np.array 会触发 "Specifying the columns using strings is only supported for dataframes"。
            import pandas as _pd

            ext_df = _pd.DataFrame([ext_values], columns=ext_feature_order)
            ext_proba = await asyncio.to_thread(ext_model.predict_proba, ext_df)
            experimental_external_probability = float(ext_proba[0][1])
            # AUDIT-2026-10-08 (P0-5 补)：同上（v1.22 处有完整说明）。
            # 与 v1.22 的差别：本路**当前是活的**（v1.21 已 deprecated 走 else 分支），
            # 实测确认 NaN 会进入响应体的 experimental_external_score 与
            # experimental_external_delta 两个字段。
            if not math.isfinite(experimental_external_probability):
                logger.error(
                    "v1.23 experimental external LR 产出非有限概率 %r，"
                    "本路对照结果作废（不影响主判定），请查特征分布与模型权重",
                    experimental_external_probability,
                )
            else:
                experimental_external_score = round(experimental_external_probability * 100, 2)
                experimental_external_level = self._score_to_level(experimental_external_score, modality="structured")
                experimental_external_model = "structured_v1.23_external_lr"
                experimental_external_available = True
                logger.info(
                    "v1.23 experimental path: score=%.2f level=%d (default_score=%.2f)",
                    experimental_external_score,
                    experimental_external_level,
                    default_score,
                )
        except Exception as exc:
            logger.warning("v1.23 experimental external LR unavailable: %s", exc)
            # P2-35：v1.23 对照路整路失败时 experimental_external_* 保持 None、
            # available=False，与「该模型未部署」在响应形态上同形，排查时看不出
            # 是没部署还是加载/推理抛异常。本路只做对照评测、不参与主判定，
            # 但对照数据静默消失需要可归因的计数。
            record_silent_degradation(
                "core.model_engine.predict.experimental_v123_unavailable"
            )

        delta = (
            round(experimental_external_score - default_score, 2) if experimental_external_score is not None else None
        )

        return {
            "experimental_external_score": experimental_external_score,
            "experimental_external_level": experimental_external_level,
            "experimental_external_model": experimental_external_model,
            "experimental_external_available": experimental_external_available,
            "experimental_external_delta": delta,
        }


    async def _run_adapter(
        self, risk_score: float, fallback_used: bool, v123_raw_score: float | None
    ) -> dict[str, Any]:
        adjusted_score = None
        adjusted_delta = None
        adjusted_safe_label = None
        adapter_available = False
        adapter_version = None

        try:
            adapter = await self._load_adapter_async()
            if adapter is not None:
                base_score = risk_score
                # C-01 修复：显式 None 检查，避免 0.0 分被替换为 base_score
                adapter_input = v123_raw_score if v123_raw_score is not None else base_score
                adapter_result = adapter.transform(base_score, adapter_input)
                adjusted_score = adapter_result["score"]
                adjusted_delta = adapter_result["delta"]
                adjusted_safe_label = adapter_result["safe_label"]
                adapter_available = True
                adapter_version = adapter.version
                logger.info(
                    "v1.24 adapter: adjusted=%.2f label=%s (raw=%.2f)",
                    adjusted_score,
                    adjusted_safe_label,
                    v123_raw_score,
                )
        except Exception as exc:
            logger.warning("v1.24 adapter unavailable: %s", exc)

        if adapter_available:
            self._incr_counter("adapter_hit")
        else:
            self._incr_counter("adapter_miss")

        return {
            "adjusted_score": adjusted_score,
            "adjusted_delta": adjusted_delta,
            "adjusted_safe_label": adjusted_safe_label,
            "adapter_available": adapter_available,
            "adapter_version": adapter_version,
            "v123_raw_score": v123_raw_score,
        }
