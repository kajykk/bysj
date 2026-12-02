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
    </el-card>
  </Transition>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import type { TextAnalyzeResult } from '@/api/userRiskApi'

interface Props {
  result: TextAnalyzeResult | null
}

defineProps<Props>()
const { t } = useI18n()
</script>

<style scoped>
.card-title {
  font-weight: 600;
}
</style>
