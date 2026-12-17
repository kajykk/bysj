<template>
  <Transition name="fade-slide">
    <el-card
      v-if="result"
      class="card-gap"
    >
      <template #header>
        <span class="card-title">{{ t('textAssess.analysisTitle') }}</span>
      </template>
      <el-descriptions
        :column="2"
        border
      >
        <el-descriptions-item :label="t('textAssess.sentimentLabel')">
          <el-tag :type="result.sentiment_label === 'negative' ? 'danger' : 'success'">
            {{ result.sentiment_label === 'negative' ? t('textAssess.sentimentNegative') : t('textAssess.sentimentPositive') }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="t('textAssess.sentimentScoreLabel')">
          {{ result.sentiment_score }}
        </el-descriptions-item>
      </el-descriptions>
      <!-- R01：人工复核登记状态（not_required 不展示；failed 明确失败与重试） -->
      <el-alert
        v-if="reviewStatusView"
        class="review-status-alert"
        :type="reviewStatusView.tone"
        :closable="false"
        show-icon
        :title="t(reviewStatusView.titleKey)"
        data-testid="text-analyze-review-status"
      >
        <p class="review-status-message">
          {{ t(reviewStatusView.messageKey) }}
        </p>
      </el-alert>
    </el-card>
  </Transition>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { TextAnalyzeResult } from '@/api/userRiskApi'
import { resolveReviewStatusView } from './reviewStatus'

interface Props {
  result: TextAnalyzeResult | null
}

const props = defineProps<Props>()
const { t } = useI18n()

const reviewStatusView = computed(() =>
  resolveReviewStatusView(props.result?.review_status, props.result?.review_required)
)
</script>

<style scoped>
.card-title {
  font-weight: 600;
}

.review-status-alert {
  margin-top: var(--spacing-md);
}

.review-status-message {
  margin: 0;
  font-size: var(--font-size-small);
  line-height: 1.6;
}
</style>
