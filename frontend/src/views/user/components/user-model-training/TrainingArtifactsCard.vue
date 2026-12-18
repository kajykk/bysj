<template>
  <el-card
    shadow="never"
    class="action-card"
  >
    <template #header>
      <span class="card-title">{{ t('userModelTraining.artifactsTitle') }}</span>
    </template>
    <!-- P1-2 角色简化：Artifacts 文件路径仅 admin 可见，学生看到状态摘要 -->
    <el-descriptions
      v-if="canTrain"
      :column="1"
      border
      class="compact-desc"
    >
      <el-descriptions-item :label="t('userModelTraining.artifactStructured')">
        models/artifacts/depression_tabular/best_model.pkl
      </el-descriptions-item>
      <el-descriptions-item :label="t('userModelTraining.artifactText')">
        models/artifacts/text_depression_classifier/text_model.pkl
      </el-descriptions-item>
      <el-descriptions-item :label="t('userModelTraining.artifactVectorizer')">
        models/artifacts/text_depression_classifier/text_tfidf.pkl
      </el-descriptions-item>
      <el-descriptions-item :label="t('userModelTraining.artifactEntry')">
        train_ml_oneclick.ps1
      </el-descriptions-item>
    </el-descriptions>
    <el-descriptions
      v-else
      :column="1"
      border
      class="compact-desc"
    >
      <el-descriptions-item :label="t('userModelTraining.artifactStructured')">
        {{ modelStatusSummary.structured }}
      </el-descriptions-item>
      <el-descriptions-item :label="t('userModelTraining.artifactText')">
        {{ modelStatusSummary.text }}
      </el-descriptions-item>
    </el-descriptions>
  </el-card>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n'

defineProps<{
  canTrain: boolean
  modelStatusSummary: { structured: string; text: string }
}>()

const { t } = useI18n()
</script>

<style scoped>
.action-card {
  min-height: 260px;
  border-radius: var(--radius-lg);
}

.card-title {
  font-weight: var(--font-weight-bold);
}

.compact-desc :deep(.el-descriptions__label) {
  width: 120px;
}

/* R14 移动端修复：模型制品是长路径（无空格），单元格不换行会把表格撑到 418px，
   在 375px 屏溢出容器。允许内容断行并收敛标签列宽。 */
.compact-desc :deep(.el-descriptions__content) {
  word-break: break-all;
}

@media (max-width: 768px) {
  .compact-desc :deep(.el-descriptions__label) {
    width: 92px;
  }
}
</style>
