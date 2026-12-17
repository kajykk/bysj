<template>
  <div>
    <TextAssessForm
      :can-use="canUse"
      @submitted="handleSubmitted"
      @analyzed="handleAnalyzed"
      @predicted="handlePredicted"
    />

    <TextAssessResultPanel
      :result="textPredictResult"
      :review="textReviewStatus"
    />

    <TextPredictionHistoryCard
      :history="textPredictionHistory"
      @clear="clearTextPredictionHistory"
      @export="exportTextPredictionHistoryCsv"
    />
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { historyKeyWithUser } from '@/utils/sensitiveStorage'
import {
  useTextPredictionHistory,
  type TextPredictionHistoryItem,
} from './composables/useTextPredictionHistory'
import type { TextPredictModelResult } from '@/api/modelApi'
import type { TextReviewStatus } from '@/api/userRiskApi'
import TextAssessForm from './text-assess/TextAssessForm.vue'
import TextAssessResultPanel from './text-assess/TextAssessResultPanel.vue'
import TextPredictionHistoryCard from './TextPredictionHistoryCard.vue'

interface Props {
  canUse: boolean
}

defineProps<Props>()
const emit = defineEmits<{
  submitted: [data: { text: string }]
}>()

// W2-2（2026-12-03）：本组件自 938 行拆分为编排层 + text-assess/ 三个子组件
// （TextAssessForm 表单/分析卡/草稿、TextAnalyzeResultCard、TextAssessResultPanel 结果展示），
// 行为与 DOM 结构零变化；拆分约定见 docs/GATES_CONVENTION.md。
const auth = useAuthStore()

// SEC-FIX (H4 补强): 匿名用户不再共享 `_u0` key (互相覆盖/可读),
// 改为会话级隔离, 且与 clearSensitiveLocalStorage 清理模式对齐
const historyKey = (base: string) => historyKeyWithUser(base, auth.user?.id)
// ISS-017 修复：历史记录增加 source 字段，区分文本分析伪造记录与真实模型预测记录
const {
  textPredictionHistory,
  load: loadTextPredictionHistory,
  save,
  unshift: unshiftTextPredictionHistory,
  clear: clearTextPredictionHistory,
  exportCsv: exportTextPredictionHistoryCsv,
} = useTextPredictionHistory(historyKey('text_prediction_history_v1'))

const textPredictResult = ref<TextPredictModelResult | null>(null)
// R01：保留最近一次文本自评的复核登记状态，供结果面板展示
const textReviewStatus = ref<TextReviewStatus | null>(null)

const handleSubmitted = (data: { text: string }) => {
  emit('submitted', data)
}

const handleAnalyzed = (
  item: TextPredictionHistoryItem,
  review?: { status?: TextReviewStatus | null }
) => {
  textReviewStatus.value = review?.status ?? null
  unshiftTextPredictionHistory(item)
}

const handlePredicted = ({ result, item }: { result: TextPredictModelResult; item: TextPredictionHistoryItem }) => {
  textPredictResult.value = result
  unshiftTextPredictionHistory(item)
  textPredictionHistory.value = textPredictionHistory.value.map(entry => ({
    ...entry,
    model_used: entry.model_used || 'text_depression_model'
  }))
  save()
}

onMounted(() => {
  loadTextPredictionHistory()
})
</script>

<style scoped>
.card-gap {
  margin-top: var(--spacing-md);
}

.header-actions {
  display: flex;
  gap: var(--spacing-sm);
}
</style>
