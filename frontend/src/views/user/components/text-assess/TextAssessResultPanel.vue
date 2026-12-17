<template>
  <Transition name="fade-slide">
    <el-card
      v-if="result"
      class="card-gap result-panel"
    >
      <template #header>
        <div class="header-row">
          <span class="card-title">{{ t('textAssess.predictResultTitle') }}</span>
          <div class="header-tags">
            <el-tag
              type="success"
              effect="light"
            >
              {{ t('textAssess.newTextModelTag') }}
            </el-tag>
            <el-tag
              v-if="result.crisis_detected"
              type="danger"
            >
              {{ t('textAssess.crisisRuleHitTag') }}
            </el-tag>
            <el-tag
              v-if="result.requires_human_review"
              type="warning"
            >
              {{ t('textAssess.humanReviewTag') }}
            </el-tag>
          </div>
        </div>
      </template>
      <!-- R01：文本自评登记的人工复核状态（由 TextAssessForm 的 analyze 响应透传） -->
      <el-alert
        v-if="reviewStatusView"
        class="review-status-alert"
        :type="reviewStatusView.tone"
        :closable="false"
        show-icon
        :title="t(reviewStatusView.titleKey)"
        data-testid="text-assess-review-status"
      >
        <p class="review-status-message">
          {{ t(reviewStatusView.messageKey) }}
        </p>
      </el-alert>
      <el-alert
        v-if="result.requires_human_review"
        class="review-alert"
        :type="result.crisis_detected ? 'error' : 'warning'"
        :closable="false"
        show-icon
        :title="t('textAssess.reviewRequiredTitle')"
      >
        <p class="review-message">
          {{ reviewAlertMessage }}
        </p>
      </el-alert>
      <PopulationScopeNotice :scope="result.population_scope" />
      <!-- 第三人称/转述命中只记录、不升级本人风险：中性信息提示，避免红色告警 -->
      <el-alert
        v-if="thirdPersonMatches.length"
        class="third-person-alert"
        type="info"
        :closable="false"
        show-icon
        :title="t('textAssess.thirdPersonNotice')"
      />
      <el-row
        :gutter="16"
        class="result-grid"
      >
        <!-- BLANK-07 修复：补充响应式断点，窄屏下两张结果卡整行堆叠 -->
        <el-col
          :xs="24"
          :sm="24"
          :md="12"
        >
          <el-card
            shadow="never"
            class="mini-result-card"
          >
            <template #header>
              <span class="mini-title">{{ t('textAssess.textPredictResultTitle') }}</span>
            </template>
            <el-result
              :icon="resultIcon"
              :title="resultHeadline"
            >
              <template #sub-title>
                <!--
                  SEC-FIX-2026-10-05: sentiment_score 原直接 .toFixed(2)。
                  后端 schemas/model_predict.py:39 该字段是 Optional
                  （模型回退路径可能不返回），为 null 时渲染期抛 TypeError
                  导致整棵子树白屏、用户刚提交的结果卡消失。
                  类型已在 api/userRiskApi.ts 一并修正为 number | null。
                -->
                <!--
                  P1-13 修复：probability 与 sentiment_score 同源同类型
                  （backend schemas/model_predict.py Optional[float]），
                  上面的注释早就指出"此处是遗漏"，但漏的正是这一行——
                  `null * 100` 直接抛 TypeError。改为与 sentiment_score
                  一致的 != null 防御，null 时显示 '-'。
                -->
                <p>{{ t('textAssess.mlPredictionLine') }}{{ result.prediction === 1 ? t('textAssess.predictionHighRisk') : t('textAssess.predictionLowRisk') }}</p>
                <p>{{ t('textAssess.probabilityLabel') }}{{ result.probability != null ? (result.probability * 100).toFixed(2) + '%' : '-' }}</p>
                <p>{{ t('textAssess.sentimentLabelField') }}{{ result.sentiment_label || t('textAssess.sentimentLabel') }}</p>
                <p>{{ t('textAssess.sentimentScoreFieldLabel') }}{{ result.sentiment_score != null ? result.sentiment_score.toFixed(2) : '-' }}</p>
                <p>{{ t('textAssess.modelNameFieldLabel') }}{{ result.model_used }}</p>
              </template>
            </el-result>
          </el-card>
        </el-col>
        <el-col
          :xs="24"
          :sm="24"
          :md="12"
        >
          <el-card
            shadow="never"
            class="mini-result-card"
          >
            <template #header>
              <span class="mini-title">{{ t('textAssess.textPredictDetailTitle') }}</span>
            </template>
            <el-descriptions
              :column="1"
              border
              size="small"
            >
              <el-descriptions-item :label="t('textAssess.predictionLabelLabel')">
                {{ predictionDisplay }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('textAssess.predictionProbabilityLabel')">
                {{ result.probability != null ? (result.probability * 100).toFixed(2) + '%' : t('textAssess.sentimentLabel') }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('textAssess.riskLevelLabel')">
                <el-tag :type="decisionTagType">
                  {{ decisionStateText }}
                </el-tag>
                <div
                  v-if="reviewReasonList.length"
                  class="review-reason-list"
                >
                  <span class="review-reason-label">{{ t('textAssess.reviewReasonsLabel') }}</span>
                  <span
                    v-for="reason in reviewReasonList"
                    :key="reason"
                    class="review-reason-item"
                  >{{ reviewReasonLabel(reason) }}</span>
                </div>
              </el-descriptions-item>
              <el-descriptions-item :label="t('textAssess.sentimentLabel')">
                {{ result.sentiment_label || t('textAssess.sentimentLabel') }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('textAssess.sentimentScoreLabel')">
                {{ result.sentiment_score != null ? result.sentiment_score.toFixed(2) : t('textAssess.sentimentLabel') }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('textAssess.modelNameLabel')">
                {{ result.model_used }}
              </el-descriptions-item>
            </el-descriptions>
          </el-card>
        </el-col>
      </el-row>
      <div
        v-if="scoreComponents"
        class="score-components"
      >
        <div class="section-header">
          <span class="mini-title">{{ t('textAssess.scoreComponentsTitle') }}</span>
          <span class="section-hint">{{ t('textAssess.scoreKindHint') }}</span>
        </div>
        <div class="component-grid">
          <div class="component-item">
            <span class="component-label">{{ t('textAssess.fusedScoreLabel') }}</span>
            <span class="component-value">{{ formatScore(result.sentiment_score) }}</span>
          </div>
          <div class="component-item">
            <span class="component-label">{{ t('textAssess.mlProbabilityLabel') }}</span>
            <span class="component-value">{{ formatPercent(scoreComponents.ml_probability) }}</span>
          </div>
          <div class="component-item">
            <span class="component-label">{{ t('textAssess.heuristicScoreLabel') }}</span>
            <span class="component-value">{{ formatScore(scoreComponents.heuristic_score) }}</span>
          </div>
          <div class="component-item">
            <span class="component-label">{{ t('textAssess.weightsLabel') }}</span>
            <span class="component-value">
              {{ t('textAssess.mlWeightShort') }} {{ formatPercent(scoreComponents.model_weight) }} /
              {{ t('textAssess.heuristicWeightShort') }} {{ formatPercent(scoreComponents.heuristic_weight) }}
            </span>
          </div>
          <div class="component-item">
            <span class="component-label">{{ t('textAssess.crisisRuleScoreLabel') }}</span>
            <span class="component-value">{{ formatScore(scoreComponents.crisis_score, 1) }}</span>
          </div>
          <div class="component-item">
            <span class="component-label">{{ t('textAssess.decisionSourceLabel') }}</span>
            <span class="component-value">
              {{ scoreComponents.decision_source === 'crisis_rule' ? t('textAssess.decisionSourceCrisis') : t('textAssess.decisionSourceFusion') }}
            </span>
          </div>
          <div
            v-if="chunkInfo"
            class="component-item"
          >
            <span class="component-label">{{ t('textAssess.chunkingLabel') }}</span>
            <span class="component-value">
              {{ t('textAssess.chunkingValue', { count: chunkInfo.chunk_count, size: chunkInfo.chunk_size, aggregation: chunkInfo.aggregation }) }}
            </span>
          </div>
        </div>
      </div>
      <div
        v-if="hasEvidence"
        class="evidence-block"
      >
        <div class="evidence-row">
          <span class="evidence-label">{{ t('textAssess.riskFactorsLabel') }}</span>
          <div class="evidence-tags">
            <el-tag
              v-for="factor in riskFactorList"
              :key="factor"
              type="danger"
              size="small"
            >
              {{ factor }}
            </el-tag>
            <span
              v-if="!riskFactorList.length"
              class="evidence-none"
            >{{ t('textAssess.noneLabel') }}</span>
          </div>
        </div>
        <div class="evidence-row">
          <span class="evidence-label">{{ t('textAssess.protectiveFactorsLabel') }}</span>
          <div class="evidence-tags">
            <el-tag
              v-for="factor in protectiveFactorList"
              :key="factor"
              type="success"
              size="small"
            >
              {{ factor }}
            </el-tag>
            <span
              v-if="!protectiveFactorList.length"
              class="evidence-none"
            >{{ t('textAssess.noneLabel') }}</span>
          </div>
        </div>
        <div class="evidence-row">
          <span class="evidence-label">{{ t('textAssess.ruleHitLabel') }}</span>
          <div class="evidence-tags">
            <el-tag
              v-for="keyword in crisisKeywords"
              :key="keyword"
              type="danger"
              effect="dark"
              size="small"
            >
              {{ keyword }}
            </el-tag>
            <span
              v-if="!crisisKeywords.length"
              class="evidence-none"
            >{{ t('textAssess.noneLabel') }}</span>
          </div>
        </div>
        <div
          v-if="suppressedKeywords.length"
          class="evidence-row evidence-muted"
        >
          <span class="evidence-label">{{ t('textAssess.suppressedRuleLabel') }}</span>
          <div class="evidence-tags">
            <el-tag
              v-for="keyword in suppressedKeywords"
              :key="keyword"
              type="info"
              size="small"
            >
              {{ keyword }}
            </el-tag>
          </div>
        </div>
      </div>
    </el-card>
  </Transition>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { TextPredictModelResult, TextReviewStatus } from '@/api/userRiskApi'
import { reviewReasonLabel, severityFromLevel } from '@/utils/riskFormatters'
import PopulationScopeNotice from '../PopulationScopeNotice.vue'
import { resolveReviewStatusView } from './reviewStatus'

interface Props {
  result: TextPredictModelResult | null
  /** R01：本次文本自评的复核登记状态；缺省/null 时不展示状态条 */
  review?: TextReviewStatus | null
}

const props = defineProps<Props>()
const { t } = useI18n()

const reviewStatusView = computed(() => resolveReviewStatusView(props.review))

// 融合分是风险分，不是置信度：分量单独展示，避免让用户把 0.8 理解为「80% 确诊」。
const scoreComponents = computed(() => props.result?.score_components ?? null)
const chunkInfo = computed(() => props.result?.chunk_info ?? null)
const crisisKeywords = computed(() => props.result?.crisis_keywords ?? [])
const suppressedKeywords = computed(() => props.result?.suppressed_crisis_keywords ?? [])
const riskFactorList = computed(() => props.result?.risk_factors ?? [])
const protectiveFactorList = computed(() => props.result?.protective_factors ?? [])
const reviewReasonList = computed(() => props.result?.review_reasons ?? [])
const thirdPersonMatches = computed(() => props.result?.third_person_matches ?? [])
// 三态门控优先：文本 risk_level 在 normal/suspect 时为 null（后端语义是「未判定」），
// 直接按等级渲染会把「待复核」伪装成「无风险」。这里统一用 text_decision_state 判定。
const decisionStateText = computed(() => {
  const result = props.result
  if (!result) return ''
  if (
    result.crisis_detected ||
    result.text_decision_state === 'high_risk' ||
    (result.risk_level != null && result.risk_level >= 3)
  ) {
    return t('textAssess.decisionHighRisk')
  }
  if (result.text_decision_state === 'suspect') return t('textAssess.decisionSuspect')
  if (result.requires_human_review) return t('textAssess.decisionPending')
  if (result.text_decision_state === 'normal') return t('textAssess.decisionNormal')
  if (result.risk_level == null) return t('textAssess.decisionPending')
  return severityFromLevel(result.risk_level)
})
// 原始 0/1 标签只是模型输出；疑似/待复核时追加说明，避免与「待复核」判定状态冲突
const predictionDisplay = computed(() => {
  const result = props.result
  if (!result) return ''
  const raw = result.prediction === 1
    ? t('textAssess.predictionHighRisk')
    : t('textAssess.predictionLowRisk')
  const awaitingFinalDecision =
    result.text_decision_state === 'suspect' ||
    (result.requires_human_review && result.text_decision_state !== 'high_risk')
  return awaitingFinalDecision ? `${raw}（${t('textAssess.rawModelLabelNote')}）` : raw
})
const decisionTagType = computed((): 'success' | 'warning' | 'danger' | 'info' => {
  const result = props.result
  if (!result) return 'info'
  if (
    result.crisis_detected ||
    result.text_decision_state === 'high_risk' ||
    (result.risk_level != null && result.risk_level >= 3)
  ) {
    return 'danger'
  }
  if (result.text_decision_state === 'suspect' || result.requires_human_review || result.risk_level == null) {
    return 'warning'
  }
  if (result.text_decision_state === 'normal') return 'success'
  return result.risk_level !== undefined && result.risk_level <= 1 ? 'success' : 'warning'
})
const hasEvidence = computed(() => Boolean(
  crisisKeywords.value.length ||
  suppressedKeywords.value.length ||
  riskFactorList.value.length ||
  protectiveFactorList.value.length
))
const reviewAlertMessage = computed(() =>
  props.result?.crisis_detected
    ? t('textAssess.reviewCrisisMessage')
    : t('textAssess.reviewHighScoreMessage')
)
// 结果卡标题不能只反映 ML 的 0/1：危机规则命中时 ML 仍可能给低分，
// 绿色「低风险」会与上方红色复核警示直接矛盾。
const resultIcon = computed(() => {
  const result = props.result
  if (!result) return 'success'
  if (
    result.crisis_detected ||
    result.text_decision_state === 'high_risk' ||
    result.text_decision_state === 'suspect' ||
    result.requires_human_review ||
    result.prediction === 1
  ) {
    return 'warning'
  }
  return 'success'
})
const resultHeadline = computed(() => {
  const result = props.result
  if (!result) return ''
  if (result.crisis_detected) return t('textAssess.crisisResultTitle')
  if (result.text_decision_state === 'high_risk') return t('textAssess.predictHighRisk')
  if (result.text_decision_state === 'suspect') return t('textAssess.reviewResultTitle')
  if (result.requires_human_review) return t('textAssess.reviewResultTitle')
  if (result.text_decision_state === 'normal') return t('textAssess.predictLowRisk')
  return result.prediction === 1 ? t('textAssess.predictHighRisk') : t('textAssess.predictLowRisk')
})
const formatPercent = (value: number | null | undefined): string =>
  value != null && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : '-'
const formatScore = (value: number | null | undefined, digits = 2): string =>
  value != null && Number.isFinite(value) ? value.toFixed(digits) : '-'
</script>

<style scoped>
.card-title {
  font-weight: 600;
}

.header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-sm);
  flex-wrap: wrap;
}

.header-tags {
  display: flex;
  align-items: center;
  gap: var(--spacing-xs);
  flex-wrap: wrap;
}

.review-alert {
  margin-bottom: var(--spacing-md);
}

.review-status-alert {
  margin-bottom: var(--spacing-md);
}

.review-status-message {
  margin: 0;
  font-size: var(--font-size-small);
  line-height: 1.6;
}

.review-message {
  margin: 0;
  font-size: var(--font-size-small);
  line-height: 1.6;
}

.third-person-alert {
  margin-bottom: var(--spacing-md);
}

.review-reason-list {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 6px;
  font-size: var(--font-size-extra-small);
  color: var(--text-secondary);
}

.review-reason-label {
  color: var(--text-regular);
}

.review-reason-item {
  padding: 1px 6px;
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  border: 1px solid var(--card-border);
}

.score-components {
  margin-top: var(--spacing-md);
  padding: var(--spacing-md);
  background: var(--surface-2);
  border: 1px solid var(--card-border);
  border-radius: var(--radius-md);
}

.section-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--spacing-sm);
  margin-bottom: var(--spacing-sm);
  flex-wrap: wrap;
}

.section-hint {
  font-size: var(--font-size-extra-small);
  color: var(--text-placeholder);
}

.component-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--spacing-sm);
}

.component-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.component-label {
  font-size: var(--font-size-extra-small);
  color: var(--text-secondary);
}

.component-value {
  font-size: var(--font-size-small);
  font-weight: 600;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}

.evidence-block {
  margin-top: var(--spacing-sm);
  display: flex;
  flex-direction: column;
  gap: var(--spacing-xs);
}

.evidence-row {
  display: flex;
  align-items: flex-start;
  gap: var(--spacing-sm);
}

.evidence-muted {
  opacity: 0.72;
}

.evidence-label {
  flex: 0 0 72px;
  font-size: var(--font-size-extra-small);
  color: var(--text-secondary);
  line-height: 22px;
}

.evidence-tags {
  display: flex;
  flex-wrap: wrap;
  gap: var(--spacing-xs);
  align-items: center;
}

.evidence-none {
  font-size: var(--font-size-extra-small);
  color: var(--text-placeholder);
}

.result-panel {
  border-radius: var(--radius-lg);
}

.result-grid {
  margin-bottom: 10px;
}

.mini-result-card {
  min-height: 260px;
  border-radius: var(--radius-lg);
}

.mini-title {
  font-weight: 600;
  color: var(--text-primary);
}
</style>
