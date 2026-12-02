"""生理指标预测（异步/同步双路径）（W2-1c 2026-12-02，自 app/core/model_engine/predict.py 的 PredictMixin 按预测域拆出）。

拆分约定与守门见 docs/GATES_CONVENTION.md；组合门面为 app/core/model_engine/predict.py。"""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

from app.core.degradation import record_silent_degradation
from app.core.exceptions import ModelException

logger = logging.getLogger(__name__)

class PhysiologicalPredictMixin:
    """生理指标预测（异步/同步双路径）。"""


    async def predict_physiological(self, physiological: dict[str, float | int]) -> dict[str, Any]:
        async with self._timed_async("predict", "physiological"):
            score, model_fallback_reason = await self._predict_physiological(physiological)
            fallback_used = model_fallback_reason is not None
            fallback_reason: str | None = model_fallback_reason
            if fallback_used:
                self._incr_fallback()

            # AUDIT-2026-10-01 (P0-3)：非有限分数必须在此截断。
            # 原实现下 NaN 会：① `score >= 50` 判 False → prediction=0；
            # ② `_score_to_level` 返回 0（"none"）；③ 响应仍写 calibrated=True。
            # 三件事叠加＝把「算不出来」伪装成「无风险且已校准」，是本系统最危险的失效模式。
            if not math.isfinite(score):
                fallback_reason = f"生理模型产出非有限分数 score={score!r}，回退启发式"
                logger.error("predict_physiological: %s", fallback_reason)
                self._incr_fallback()
                score = self._physiological_heuristic_fallback(physiological, reason=fallback_reason)
                fallback_used = True
                if not math.isfinite(score):
                    # 启发式也给不出有限值 → 显式失败，绝不伪装成"无风险"
                    raise ModelException(
                        "MODEL_NON_FINITE_SCORE",
                        "生理模态无法产出有限风险分数（模型与启发式均失败），拒绝返回『无风险』判定。",
                    )

            prediction = 1 if score >= 50 else 0
            probability = round(score / 100.0, 4)

            # 置信度计算 (新增)
            base_confidence = 0.8
            missing_count = 0
            for key in [
                "sleep_hours",
                "sleep_quality",
                "exercise_minutes",
                "heart_rate",
                "systolic_bp",
                "diastolic_bp",
                "steps",
            ]:
                value = physiological.get(key)
                if value is None:
                    missing_count += 1
                    continue
                try:
                    if not math.isfinite(float(value)):
                        missing_count += 1
                except (TypeError, ValueError):
                    missing_count += 1
            confidence = base_confidence - (missing_count * 0.1)
            if confidence < 0.3:
                confidence = 0.3

            data_quality = "complete" if missing_count == 0 else "partial" if missing_count <= 2 else "poor"

            return {
                "prediction": prediction,
                "probability": probability,
                "risk_score": round(score, 2),
                "risk_level": self._score_to_level(score, "physiological"),
                # AUDIT-2026-10-01 (P1-14)：回退时如实上报，不再谎报为 DL 模型 + calibrated
                "model_used": ("physiological_heuristic_fallback" if fallback_used else "physiological_model_v2_dl"),
                "confidence": round(confidence, 2),
                "data_quality": data_quality,
                "calibrated": not fallback_used,
                "fallback_used": fallback_used,
                "fallback_reason": fallback_reason,
            }


    async def _predict_physiological(self, data: dict[str, float | int]) -> tuple[float, str | None]:
        """返回 (风险分, 降级原因)。降级原因非空时调用方必须如实上报。"""
        fallback_reason = None

        # L-Core-5 修复：移除无效的 PyTorch 早期检查。生理模型 framework 为 numpy
        # （见 model_registry 中 physiological_model_v2_dl 的 feature_schema），
        # 不依赖 PyTorch；原检查会在无 PyTorch 环境下误判模型不可用，直接走 fallback。

        try:
            # M-06 修复：将 CPU 密集型的同步推理逻辑放到线程池中执行，避免阻塞事件循环
            # load_model/scaler.transform/predict_proba 等操作可能耗时较长
            prob = await asyncio.to_thread(self._predict_physiological_sync, data)
            return prob, None
        except ModelException:
            raise
        except FileNotFoundError as exc:
            fallback_reason = "model_not_found"
            logger.warning("MLP model not found, falling back to heuristic: %s", exc)
            # P2-35 第六批：生理模型缺失 → 启发式分，无 _incr_fallback 计数
            record_silent_degradation(
                "core.model_engine.predict.physiological_model_not_found"
            )
        except ImportError as exc:
            # L-Core-5：依赖缺失（如 numpy/pandas/sklearn），不再特指 PyTorch
            fallback_reason = "dependency_not_installed"
            logger.warning("Required dependency not installed, falling back to heuristic: %s", exc)
        except Exception as exc:
            fallback_reason = "prediction_error"
            logger.warning("MLP prediction failed, falling back to heuristic: %s", exc)
            # P2-35 第六批：生理推理失败 → 启发式分，无 _incr_fallback 计数
            record_silent_degradation(
                "core.model_engine.predict.physiological_prediction_failed"
            )

        # Fallback to heuristic
        return self._physiological_heuristic_fallback(data, fallback_reason), fallback_reason


    def _predict_physiological_sync(self, data: dict[str, float | int]) -> float:
        """同步执行生理模型推理（M-06：从 _predict_physiological 提取，供 asyncio.to_thread 调用）。"""
        import numpy as np
        import pandas as pd

        from app.ml.model_loader import (
            CLEANER_STATS_PATH,
            check_model_exists,
            load_cleaner,
            load_feature_names,
            load_model,
            load_scaler,
        )

        if not check_model_exists():
            raise ModelException(
                code="MODEL_NOT_FOUND",
                message="Model artifacts not found (physiological_optimized)",
                status_code=503,
                layer="L1_PRIMARY_MODEL",
                fallback_to="L4_HEURISTIC",
            )

        model = load_model()
        scaler = load_scaler()
        feature_names = load_feature_names()

        # P1-ML-005 修复：加载训练时的 DataCleaner 统计量，确保推理时特征工程一致
        cleaner = None
        if CLEANER_STATS_PATH.exists():
            try:
                cleaner = load_cleaner()
            except Exception as clean_exc:
                logger.warning("Failed to load cleaner stats, using raw input: %s", clean_exc)
                # P2-35： cleaner 统计量缺失时特征工程（中位数填充/极端值裁剪/
                # Winsorization）被整体跳过，模型拿到未清洗的原始输入——预测值
                # 失真但形态正常。姊妹路径 predict_lite 同型失败有 _incr_fallback
                # 计数，本路径此前零计数，必须补上。
                record_silent_degradation(
                    "core.model_engine.predict.physiological_cleaner_fallback"
                )

        # Build raw feature dict with original 7 features
        raw_data = {
            "sleep_hours": float(data.get("sleep_hours", 7)),
            "sleep_quality": float(data.get("sleep_quality", 5)),
            "exercise_minutes": float(data.get("exercise_minutes", 30)),
            "heart_rate": float(data.get("heart_rate", 70)),
            "systolic_bp": float(data.get("systolic_bp", 120)),
            "diastolic_bp": float(data.get("diastolic_bp", 80)),
            "steps": float(data.get("steps", 5000)),
        }

        # P1-ML-005 修复：应用训练时的 DataCleaner.transform_single
        # 执行与训练一致的：中位数填充 + 极端值裁剪 + Winsorization 边界裁剪
        if cleaner is not None:
            cleaned_data = cleaner.transform_single(raw_data)
        else:
            # 回退：仅应用固定生理阈值裁剪（无训练集统计量）
            from app.ml.data_cleaner import EXTREME_THRESHOLDS

            cleaned_data = {}
            for col, val in raw_data.items():
                if val is None or (isinstance(val, float) and np.isnan(val)):
                    cleaned_data[col] = 0.0
                else:
                    cleaned_data[col] = float(val)
                if col in EXTREME_THRESHOLDS:
                    low, high = EXTREME_THRESHOLDS[col]
                    cleaned_data[col] = max(low, min(high, cleaned_data[col]))

        # P1-ML-005 修复：使用训练时的 engineer_features 函数，确保派生特征计算公式一致
        from app.ml.feature_engineering import engineer_features

        df_single = pd.DataFrame([cleaned_data])
        df_engineered = engineer_features(df_single)

        # Build feature array in correct order
        feature_array = np.array(
            [[df_engineered.iloc[0][f] for f in feature_names]],
            dtype=np.float32,
        )
        scaled = scaler.transform(feature_array)
        # P1-ML-005 修复：移除推理时额外的 np.clip(scaled, -5.0, 5.0)
        # 训练时未应用此 clip，推理时应用会导致分布偏移
        for li, layer in enumerate(model.layers):
            if "bn_running_mean" in layer:
                rm = layer["bn_running_mean"]
                rv = layer["bn_running_var"]
                if np.allclose(rm, 0) and np.allclose(rv, 1):
                    logger.warning(
                        "PhysiologicalMLP layer %d BN running stats NOT loaded (mean=0, var=1), reloading model",
                        li,
                    )
                    model = load_model()
                    scaler = load_scaler()
                    feature_names = load_feature_names()
                    feature_array = np.array(
                        [[df_engineered.iloc[0][f] for f in feature_names]],
                        dtype=np.float32,
                    )
                    scaled = scaler.transform(feature_array)
                    # M-Core-7 修复：重载后重新验证 BN running stats，
                    # 若仍异常则抛 ModelException 走降级路径，避免带错误 stats 推理。
                    for verify_layer in model.layers:
                        if "bn_running_mean" in verify_layer:
                            v_rm = verify_layer["bn_running_mean"]
                            v_rv = verify_layer["bn_running_var"]
                            if np.allclose(v_rm, 0) and np.allclose(v_rv, 1):
                                raise ModelException(
                                    code="BN_STATS_LOAD_FAILED",
                                    message="BN running stats still invalid after model reload",
                                    status_code=503,
                                    layer="L1_PRIMARY_MODEL",
                                    fallback_to="L4_HEURISTIC",
                                )
                    break
        proba = model.predict_proba(scaled)
        prob = float(proba[0][0])
        return round(prob * 100, 2)
