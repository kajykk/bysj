"""文本预测主流程（分块聚合、BERT 单/批、影子预测触发、决策状态）（W2-1c 2026-12-02，自 app/core/model_engine/predict.py 的 PredictMixin 按预测域拆出）。

拆分约定与守门见 docs/GATES_CONVENTION.md；组合门面为 app/core/model_engine/predict.py。"""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

from app.core.config import settings
from app.core.degradation import record_silent_degradation
from app.core.ml_decision_thresholds import (
    TEXT_DECISION_STATE_HIGH_RISK,
    TEXT_DECISION_STATE_NORMAL,
    TEXT_DECISION_STATE_SUSPECT,
    TEXT_DECISION_THRESHOLD_SOURCE,
    classify_text_probability,
)
from app.core.model_engine.text_chunking import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    aggregate_chunk_probabilities,
    split_text_chunks,
)
from app.core.model_engine.text_fusion import fuse_text_signals

logger = logging.getLogger(__name__)

class TextPredictMixin:
    """文本预测主流程（分块聚合、BERT 单/批、影子预测触发、决策状态）。"""


    async def predict_text(self, text: str) -> dict[str, Any]:
        async with self._timed_async("predict", "text"):
            # 1. 危机检测 (新增)
            crisis_result = self.crisis_detector.scan(text)

            # 2. ML 模型预测 (已有)
            ml_result = await self._predict_text_ml(text)

            # D2：任何文本模型路径（双语主模型 / 英文回退 / 启发式回退）都必须在
            # 统一出口带出三态。此处只做防御性补齐（正常路径已在
            # _predict_text_ml 收敛），避免降级或测试替身漏字段时静默退回两态。
            if not ml_result.get("text_decision_state"):
                ml_result = self._apply_text_decision_state(
                    dict(ml_result),
                    float(
                        ml_result.get("probability")
                        if ml_result.get("probability") is not None
                        else ml_result.get("sentiment_score", 0.0) or 0.0
                    ),
                )

            # S3 P4 影子模式: 异步对拍 M2 BERT vs 生产结果 (fire-and-forget, 不阻塞)
            self._maybe_fire_shadow_predict(text, ml_result)

            # 3. 文本风险分析 (新增)
            text_analysis = self.text_analyzer.analyze(text)

            # 4. 融合 ML 与启发式分量（纯函数，便于单独验证权重与解释）
            fusion = fuse_text_signals(
                ml_probability=float(ml_result.get("sentiment_score", 0.0)),
                heuristic_score=float(
                    text_analysis.get("heuristic_sentiment_score", 0.0)
                ),
                crisis_score=float(crisis_result["crisis_score"]),
                crisis_detected=bool(crisis_result["crisis_detected"]),
                requires_corroboration=bool(
                    crisis_result.get("requires_corroboration", False)
                ),
                matched_categories=crisis_result.get("matched_categories", []),
                critical_intent=bool(crisis_result.get("critical_intent", False)),
            )

            # D2：文本概率三态门控（normal / suspect / high_risk）。
            text_decision_state = ml_result.get("text_decision_state")
            # fuse_text_signals 仅在危机命中时给出等级；None 表示“尚未判定”，
            # 不能一律映射成 0。正常概率可按文本阈值给出分数等级；疑似区间
            # 保留 None 并强制复核。第三人称转述同样保留 None，但 D4 下不
            # 因文本概率追加本人复核原因；若融合层另有危机/高分原因则仍复核。
            risk_level = fusion["risk_level"]
            requires_human_review = bool(fusion["requires_human_review"])
            review_reasons = list(fusion["review_reasons"])
            third_person_only = bool(
                crisis_result.get("third_person_matches")
            ) and not crisis_result["crisis_detected"]

            if (
                risk_level is None
                and not third_person_only
                and text_decision_state == TEXT_DECISION_STATE_NORMAL
            ):
                risk_level = self._score_to_level(
                    float(fusion["sentiment_score"]) * 100.0,
                    modality="text",
                )

            # D4：第三人称/转述命中只记录，不因文本概率把本人风险升级。
            if not third_person_only:
                if text_decision_state == TEXT_DECISION_STATE_SUSPECT:
                    # 0.30–0.55：不直接判高风险，但必须人工复核。
                    requires_human_review = True
                    if "text_suspect_probability" not in review_reasons:
                        review_reasons.append("text_suspect_probability")
                elif text_decision_state == TEXT_DECISION_STATE_HIGH_RISK:
                    requires_human_review = True
                    if "text_high_risk_probability" not in review_reasons:
                        review_reasons.append("text_high_risk_probability")
                    risk_level = max(risk_level or 0, 3)

            # 5. 合并结果：分量与复核建议随结果返回，界面不得把融合分当置信度
            result = {
                **ml_result,
                "sentiment_label": fusion["sentiment_label"],
                "sentiment_score": fusion["sentiment_score"],
                "distress_score": fusion["distress_score"],
                # 统一风险分口径为 0–100；_common 持久化直接读取 risk_score。
                "risk_score": fusion["distress_score"],
                "crisis_score": crisis_result["crisis_score"],
                "risk_factors": text_analysis["risk_factors"],
                "protective_factors": text_analysis["protective_factors"],
                "risk_evidence": text_analysis.get("risk_evidence", {}),
                "protective_evidence": text_analysis.get("protective_evidence", {}),
                "crisis_detected": crisis_result["crisis_detected"],
                "crisis_keywords": crisis_result["matched_keywords"],
                "matched_categories": crisis_result.get("matched_categories", []),
                "suppressed_crisis_keywords": [
                    item["keyword"]
                    for item in crisis_result.get("suppressed_matches", [])
                ],
                "third_person_matches": crisis_result.get(
                    "third_person_matches", []
                ),
                "score_components": fusion["score_components"],
                # R02：顶层暴露 critical_intent / requires_corroboration，
                # 让融合层与接口调用方按同一口径判定是否允许 4 级，不必解析 components。
                "critical_intent": bool(fusion["score_components"]["critical_intent"]),
                "requires_corroboration": bool(
                    crisis_result.get("requires_corroboration", False)
                ),
                # 未判定必须显式 null，不能以 0 伪装成「无风险」。
                "risk_level": risk_level,
                "requires_human_review": requires_human_review,
                "review_reasons": review_reasons,
            }
            if fusion["crisis_override"]:
                result["crisis_override"] = True

            return result


    def _maybe_fire_shadow_predict(
        self,
        text: str,
        production_result: dict[str, Any],
    ) -> None:
        """S3 P4 影子模式: 异步触发 M2 BERT 对拍 (fire-and-forget).

        生产请求仍用 TF-IDF (或现有 BERT) 结果, 此处仅异步触发 M2 BERT 推理
        做对拍记录, 不阻塞主请求, 失败不影响生产.

        ARCH-FIX-2026-10-05: 原实现在此直接
        `from app.services.shadow_mode_service import get_shadow_mode_service`,
        构成 core → services 的跨层反向依赖。core 被 import 时就会拉起
        services + ML 依赖树, 使「只想用 ModelEngine 做纯推理」的脚本/单测
        也必须能 import 完整依赖树（缺 transformers 即在 import 期炸）。
        现改为调用注入的 self._shadow_sink（见 core/model_engine/shadow_sink.py），
        依赖方向变为 services → core。未注入时是 NullShadowSink（no-op），
        因此影子模式不可用绝不影响生产推理。
        """
        if not getattr(settings, "shadow_mode_text_enabled", False):
            return
        try:
            sink = getattr(self, "_shadow_sink", None)
            if sink is None:
                return
            sample_rate = getattr(settings, "shadow_mode_text_sample_rate", 1.0)
            sink.fire_shadow_predict(text, production_result, sample_rate=sample_rate)
        except Exception as e:
            # 对拍是旁路功能, 任何失败都不得影响生产结果。
            # 注意用 debug 而非 error: 这条路径失败通常是影子侧配置问题,
            # 高频触发时会淹没真实故障日志。
            logger.debug("[SHADOW] 触发失败 (不影响生产): %s", str(e)[:150])
            # P2-35：影子触发是 fire-and-forget——样本静默丢失，对拍覆盖率
            # 悄悄归零而无任何告警（激活校验的依据就是这么缺掉的），必须计数。
            record_silent_degradation(
                "core.model_engine.predict.shadow_predict_trigger_failed"
            )


    async def _predict_text_ml(self, text: str) -> dict[str, Any]:
        """ML 模型预测文本情感。

        三级回退策略 (2026-10: BERT 首选已移除——Docker 镜像无 transformers、
        无本地 BERT 权重，Level 1 永远走异常路径，白白增加 ~60ms 并污染
        fallback 计数；主路径为双语 TF-IDF + LR):
        1. 双语 TF-IDF + LR（中英双语，jieba 中文分词）
        2. 英文主 TF-IDF + LR -> 启发式回退（基于 TextAnalyzer 启发式情感分数）

        Returns:
            包含 prediction/probability/sentiment_score/model_used 的字典。
        """
        # Level 1: 双语 TF-IDF + LR (中英双语, 覆盖中文流量)
        model_used = "text_improved_bilingual_model"
        try:
            tfidf = await self._load_model_async("text_improved_bilingual_tfidf")
            model = await self._load_model_async("text_improved_bilingual_model")
        except Exception as exc:
            # Level 3: 双语模型不可用 -> 英文主模型
            logger.warning("Bilingual text model unavailable, falling back to primary: %s", exc)
            try:
                tfidf = await self._load_model_async("text_depression_tfidf")
                model = await self._load_model_async("text_depression_model")
                model_used = "text_depression_model"
            except Exception as primary_exc:
                # 三级回退：所有 ML 模型不可用时，使用启发式分数
                logger.warning(
                    "All text ML models unavailable, using heuristic fallback: %s",
                    primary_exc,
                )
                # P2-35 第六批：本路径**没有** _incr_fallback 计数（与
                # structured/lite 回退不同），模型分静默变启发式分在 /metrics
                # 里完全不可见 → 接 silent_degradation_total。
                record_silent_degradation(
                    "core.model_engine.predict.text_ml_all_unavailable"
                )
                fallback = self._text_heuristic_fallback(text)
                return self._apply_text_decision_state(
                    fallback, float(fallback.get("probability", 0.0) or 0.0)
                )

        chunks = split_text_chunks(text)
        if not chunks:
            fallback = self._text_heuristic_fallback(text)
            return self._apply_text_decision_state(
                fallback, float(fallback.get("probability", 0.0) or 0.0)
            )

        vector = await asyncio.to_thread(
            tfidf.transform, [chunk.text for chunk in chunks]
        )
        proba = await asyncio.to_thread(model.predict_proba, vector)
        probabilities = [float(row[1]) for row in proba]

        # AUDIT-2026-10-08 (P0-5)：本项目唯一**完全无防护**的推理出口。
        # 与 structured/lite 不同，本路径不经过 `_score_to_level`，所以
        # `risk_thresholds.ensure_finite_score` 兜不到这里。实测（假模型
        # predict_proba → NaN）改前实际输出：
        #   probability=nan, prediction=0, sentiment_label="positive"
        # 也就是说「模型算不出来」被原样表达成「正面情绪、无风险」，且响应里
        # 连 fallback_used 都没有 —— 调用方无从察觉。这正是 P0-3 注释里描述的
        # 最危险失效模式，在本路径上是真实发生的。
        #
        # 处置：回退到启发式（与 Level 2/3 一致的降级语义），并**如实标记**
        # fallback_used / fallback_reason，绝不静默给出「无风险」。
        non_finite = [p for p in probabilities if not math.isfinite(p)]
        if non_finite:
            reason = (
                f"文本模型产出非有限概率 probability={non_finite[0]!r}，"
                "回退启发式情感分析"
            )
            logger.error("_predict_text_ml: %s (model_used=%s)", reason, model_used)
            result = self._text_heuristic_fallback(text)
            # _text_heuristic_fallback 自身已带 model_used=text_heuristic_fallback,
            # 这里补上模型侧失效的原因, 便于排查「究竟是模型坏了还是输入差」。
            result["fallback_used"] = True
            result["fallback_reason"] = reason
            result["ml_model_used"] = model_used
            return self._apply_text_decision_state(
                result, float(result.get("probability", 0.0) or 0.0)
            )

        # P2：长文本按句界切块后逐块推理，并按 max 聚合。整段送入 TF-IDF
        # 时，一小段高风险自述会被其余日常内容稀释到阈值以下。
        probability = aggregate_chunk_probabilities(probabilities)

        # D2 统一出口：双语主模型、英文回退模型（原本走模型自带 predict 两态）
        # 与启发式回退都在这里收敛为 normal / suspect / high_risk，
        # 避免降级路径悄悄退回单阈值判定。
        result: dict[str, Any] = {
            "probability": round(probability, 4),
            "sentiment_score": round(probability, 4),
            "model_used": model_used,
        }
        if len(chunks) > 1:
            result["chunk_info"] = {
                "chunk_count": len(chunks),
                "chunk_size": DEFAULT_CHUNK_SIZE,
                "chunk_overlap": DEFAULT_CHUNK_OVERLAP,
                "aggregation": "max",
                "chunk_probabilities": [round(p, 4) for p in probabilities],
                "chunk_offsets": [[chunk.start, chunk.end] for chunk in chunks],
            }
        return self._apply_text_decision_state(result, probability)


    def _apply_text_decision_state(
        self, result: dict[str, Any], probability: float
    ) -> dict[str, Any]:
        """把任意文本模型路径的结果收敛到 D2 三态出口。

        语义与 ``classify_text_probability`` 一致：
        < 下界 ``normal``；下界~上界 ``suspect``（不判高风险但必须人工复核）；
        > 上界 ``high_risk``。阈值来自 Settings（SSOT 常量默认）。

        双语主模型、英文回退模型、启发式回退全部经过本方法，因此任何一条
        文本路径都会输出 ``text_decision_state`` / ``requires_human_review``，
        不会因降级而退回「模型自带 predict 的单阈值两态」。
        """
        lower = float(settings.text_bilingual_decision_threshold)
        # ROUND_35: text_bilingual_review_threshold 已在 Settings 声明默认值，
        # 原先 getattr 以 lower 作兜底等于私自引入第二份默认值来源（且语义不同：
        # 会让上界塌到下界，suspect 区间消失）。配置默认值只能有一个来源。
        upper = float(settings.text_bilingual_review_threshold)
        try:
            prob = float(probability)
        except (TypeError, ValueError):
            prob = 0.0
        if not math.isfinite(prob):
            prob = 0.0
        # 概率标度按 [0,1] 钳制：启发式回退的原始情感分区间是 [-1,1]。
        prob = max(0.0, min(1.0, prob))

        state = classify_text_probability(
            prob, lower_threshold=lower, upper_threshold=upper
        )
        prediction = 1 if state == TEXT_DECISION_STATE_HIGH_RISK else 0
        review_reasons: list[str] = []
        if state == TEXT_DECISION_STATE_SUSPECT:
            review_reasons.append("text_suspect_probability")
        elif state == TEXT_DECISION_STATE_HIGH_RISK:
            review_reasons.append("text_high_risk_probability")

        result.update(
            {
                "prediction": prediction,
                "probability": round(prob, 4),
                "sentiment_score": round(prob, 4),
                "sentiment_label": "negative" if prediction == 1 else "positive",
                "text_decision_state": state,
                "text_decision_thresholds": {
                    "suspect_lower": lower,
                    "high_upper": upper,
                    "source": TEXT_DECISION_THRESHOLD_SOURCE,
                },
                "requires_human_review": bool(review_reasons),
                "review_reasons": review_reasons,
            }
        )
        return result


    async def _predict_text_bert_single(self, text: str) -> dict[str, Any] | None:
        """已移除 (2026-10): BERT 首选分支下线，主路径为双语 TF-IDF + LR。

        Docker 镜像无 transformers、无本地 BERT 权重，该分支永远走异常路径。
        保留空壳以兼容旧的外部调用，恒返回 None（= 走 TF-IDF）。
        """
        return None


    async def _predict_text_bert_batch(self, texts: list[str]) -> list[dict[str, Any] | None]:
        """已移除 (2026-10): 同 _predict_text_bert_single，恒返回全 None。"""
        return [None] * len(texts)
