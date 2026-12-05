<template>
  <el-card>
    <template #header>
      <span class="card-title">{{ t('userSettings.crisis.title') }}</span>
    </template>
    <p class="card-desc">
      {{ t('userSettings.crisis.desc') }}
    </p>

    <div class="crisis-list">
      <div class="crisis-item crisis-item--emergency">
        <div class="crisis-main">
          <div class="crisis-head">
            <span class="crisis-name">{{ t('userSettings.crisis.emergencyTitle') }}</span>
            <span class="crisis-number">{{ t('userSettings.crisis.emergencyNumber') }}</span>
          </div>
          <p class="crisis-desc">
            {{ t('userSettings.crisis.emergencyDesc') }}
          </p>
        </div>
      </div>
    </div>
    <p class="crisis-support">
      {{ t('userSettings.crisis.supportDesc') }}
    </p>
  </el-card>
</template>

<script setup lang="ts">
defineOptions({ name: 'CrisisCard' })
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
</script>

<style scoped>
.card-title {
  font-weight: var(--font-weight-semibold);
}

.card-desc {
  margin: 0 0 var(--spacing-md);
  color: var(--text-secondary);
  font-size: var(--font-size-small);
  line-height: 1.6;
}

.crisis-list {
  display: flex;
  flex-direction: column;
  gap: var(--spacing-sm);
}

.crisis-item {
  display: flex;
  align-items: center;
  gap: var(--spacing-md);
  padding: var(--spacing-md);
  border-radius: var(--radius-md);
  background-color: var(--bg-page);
  border-left: 3px solid transparent;
}

.crisis-item--emergency {
  border-left-color: var(--danger-color);
}

.crisis-main {
  flex: 1;
  min-width: 0;
}

.crisis-head {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: var(--spacing-xs) var(--spacing-sm);
}

.crisis-name {
  font-weight: var(--font-weight-medium);
}

.crisis-number {
  font-variant-numeric: tabular-nums;
  font-size: var(--font-size-large);
  font-weight: var(--font-weight-semibold);
  color: var(--text-primary);
  letter-spacing: 0.01em;
}

.crisis-desc {
  margin: var(--spacing-xs) 0 0;
  font-size: var(--font-size-extra-small);
  color: var(--text-secondary);
  line-height: 1.5;
}

.crisis-support {
  margin: var(--spacing-md) 0 0;
  color: var(--text-secondary);
  font-size: var(--font-size-small);
  line-height: 1.6;
}

@media (max-width: 480px) {
  .crisis-item {
    flex-direction: column;
    align-items: stretch;
  }
}
</style>
