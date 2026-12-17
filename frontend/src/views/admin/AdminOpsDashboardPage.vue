<!-- frontend/src/views/admin/AdminOpsDashboardPage.vue -->
<template>
  <div class="ops-dashboard-page">
    <header class="page-header">
      <div>
        <h2>{{ t('adminOpsDashboard.title') }}</h2>
        <p>{{ t('adminOpsDashboard.subtitle') }}</p>
      </div>
      <div class="header-actions">
        <span class="last-updated">
          {{ t('adminOpsDashboard.lastUpdated') }}：{{ lastUpdatedText }}
        </span>
        <el-button
          type="primary"
          :loading="loading"
          @click="load"
        >
          {{ t('common.refresh') }}
        </el-button>
      </div>
    </header>

    <el-alert
      v-if="pageError"
      :title="pageError"
      type="error"
      :closable="false"
      show-icon
      class="load-error"
    >
      <template #default>
        <el-button
          link
          type="primary"
          @click="load"
        >
          {{ t('common.retry') }}
        </el-button>
      </template>
    </el-alert>

    <div
      v-loading="loading"
      class="dashboard-body"
    >
      <el-empty
        v-if="!loading && !overview && !pageError"
        :description="t('adminOpsDashboard.empty')"
      />
      <template v-else-if="overview">
        <BentoCell :title="t('adminOpsDashboard.overviewTitle')">
          <div class="stat-grid">
            <div
              v-for="card in overviewCards"
              :key="card.key"
              class="stat-card"
            >
              <span class="stat-label">{{ card.label }}</span>
              <strong class="stat-value">{{ card.value }}</strong>
            </div>
          </div>
        </BentoCell>

        <BentoCell :title="t('adminOpsDashboard.reviewMetricsTitle')">
          <div class="stat-grid">
            <div
              v-for="card in reviewCards"
              :key="card.key"
              class="stat-card"
            >
              <span class="stat-label">{{ card.label }}</span>
              <strong class="stat-value">{{ card.value }}</strong>
            </div>
          </div>
          <div class="metric-foot">
            <el-tag
              size="small"
              :type="slaTagType"
            >
              {{ slaText }}
            </el-tag>
            <span class="metric-hint">
              {{ t('adminOpsDashboard.periodDays', { days: metrics7d?.period_days ?? 7 }) }}
            </span>
          </div>
        </BentoCell>

        <div class="two-column">
          <BentoCell :title="t('adminOpsDashboard.crisisTitle')">
            <div class="stat-grid stat-grid--compact">
              <div class="stat-card">
                <span class="stat-label">{{ t('adminOpsDashboard.crisis24h') }}</span>
                <strong class="stat-value">{{ overview.crisis?.count_24h ?? '—' }}</strong>
              </div>
              <div class="stat-card">
                <span class="stat-label">{{ t('adminOpsDashboard.crisis7d') }}</span>
                <strong class="stat-value">{{ overview.crisis?.count_7d ?? '—' }}</strong>
              </div>
            </div>
            <div class="distribution">
              <span class="distribution-title">{{ t('adminOpsDashboard.distribution') }}</span>
              <div class="tag-row">
                <el-tag
                  v-for="(count, key) in overview.crisis?.status_distribution_7d ?? {}"
                  :key="`crisis-${key}`"
                  size="small"
                  type="info"
                  effect="plain"
                >
                  {{ statusLabel(String(key)) }} · {{ count }}
                </el-tag>
                <span
                  v-if="!hasEntries(overview.crisis?.status_distribution_7d)"
                  class="metric-hint"
                >
                  {{ t('adminOpsDashboard.noData') }}
                </span>
              </div>
            </div>
          </BentoCell>

          <BentoCell :title="t('adminOpsDashboard.contentTitle')">
            <div class="stat-grid stat-grid--compact">
              <div class="stat-card">
                <span class="stat-label">{{ t('adminOpsDashboard.contentTotal') }}</span>
                <strong class="stat-value">{{ overview.content?.total ?? '—' }}</strong>
              </div>
            </div>
            <div class="distribution">
              <span class="distribution-title">{{ t('adminOpsDashboard.statusDistribution') }}</span>
              <div class="tag-row">
                <el-tag
                  v-for="(count, key) in overview.content?.status_distribution ?? {}"
                  :key="`content-status-${key}`"
                  size="small"
                  type="info"
                  effect="plain"
                >
                  {{ statusLabel(String(key)) }} · {{ count }}
                </el-tag>
                <span
                  v-if="!hasEntries(overview.content?.status_distribution)"
                  class="metric-hint"
                >
                  {{ t('adminOpsDashboard.noData') }}
                </span>
              </div>
            </div>
            <div class="distribution">
              <span class="distribution-title">{{ t('adminOpsDashboard.typeDistribution') }}</span>
              <div class="tag-row">
                <el-tag
                  v-for="(count, key) in overview.content?.type_distribution ?? {}"
                  :key="`content-type-${key}`"
                  size="small"
                  effect="plain"
                >
                  {{ key }} · {{ count }}
                </el-tag>
                <span
                  v-if="!hasEntries(overview.content?.type_distribution)"
                  class="metric-hint"
                >
                  {{ t('adminOpsDashboard.noData') }}
                </span>
              </div>
            </div>
          </BentoCell>
        </div>

        <BentoCell :title="t('adminOpsDashboard.feedbackTitle')">
          <div class="stat-grid stat-grid--compact">
            <div class="stat-card">
              <span class="stat-label">{{ t('adminOpsDashboard.feedback7d') }}</span>
              <strong class="stat-value">{{ overview.feedback?.count_7d ?? '—' }}</strong>
            </div>
            <div class="stat-card">
              <span class="stat-label">{{ t('adminOpsDashboard.agreementRate') }}</span>
              <strong class="stat-value">{{ agreementRateText }}</strong>
            </div>
            <div class="stat-card">
              <span class="stat-label">{{ t('adminOpsDashboard.killSwitchTitle') }}</span>
              <el-tag
                size="small"
                :type="killSwitchPaused ? 'danger' : 'success'"
              >
                {{ killSwitchPaused ? t('adminOpsDashboard.killSwitchPaused') : t('adminOpsDashboard.killSwitchRunning') }}
              </el-tag>
              <span class="metric-hint">
                {{ t('adminOpsDashboard.killSwitchSource') }}：{{ killSwitchSource }}
              </span>
            </div>
          </div>
        </BentoCell>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'AdminOpsDashboardPage' })

import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import BentoCell from '@/components/common/BentoCell.vue'
import { adminApi } from '@/api/adminApi'
import { opsDashboardApi, type OpsDashboardOverview, type ReviewMetricsResult } from '@/api/opsDashboard'
import { normalizeHttpErrorInfo } from '@/utils/httpError'

type AdminStats = Awaited<ReturnType<typeof adminApi.getAdminStats>>

const { t, locale } = useI18n()

const overview = ref<OpsDashboardOverview | null>(null)
const metrics24h = ref<ReviewMetricsResult | null>(null)
const metrics7d = ref<ReviewMetricsResult | null>(null)
const adminStats = ref<AdminStats | null>(null)
const loading = ref(false)
const pageError = ref('')
const lastLoadedAt = ref<string | null>(null)

const lastUpdatedText = computed(() => formatDateTime(overview.value?.generated_at ?? lastLoadedAt.value))

const overviewCards = computed(() => [
  { key: 'users', label: t('adminOpsDashboard.users'), value: adminStats.value?.total_users ?? '—' },
  { key: 'counselors', label: t('adminOpsDashboard.counselors'), value: adminStats.value?.total_counselors ?? '—' },
  { key: 'warnings', label: t('adminOpsDashboard.todayWarnings'), value: adminStats.value?.today_warnings ?? '—' },
  { key: 'unhandled', label: t('adminOpsDashboard.todayUnhandledWarnings'), value: adminStats.value?.today_unhandled_warnings ?? '—' },
  { key: 'reviewPending', label: t('adminOpsDashboard.reviewPending'), value: metrics7d.value?.total_pending ?? '—' },
  { key: 'crisisPending', label: t('adminOpsDashboard.crisisPending'), value: metrics7d.value?.crisis_pending ?? '—' },
  { key: 'crisis24h', label: t('adminOpsDashboard.crisis24h'), value: overview.value?.crisis?.count_24h ?? '—' },
  { key: 'contentTotal', label: t('adminOpsDashboard.contentTotal'), value: overview.value?.content?.total ?? '—' },
])

const reviewCards = computed(() => [
  { key: 'review24h', label: t('adminOpsDashboard.review24h'), value: metrics24h.value?.recent_7d_count ?? '—' },
  { key: 'review7d', label: t('adminOpsDashboard.review7d'), value: metrics7d.value?.recent_7d_count ?? '—' },
  { key: 'pending', label: t('adminOpsDashboard.reviewPending'), value: metrics7d.value?.status_distribution?.pending ?? '—' },
  { key: 'inReview', label: t('adminOpsDashboard.reviewInProgress'), value: metrics7d.value?.status_distribution?.in_review ?? '—' },
  { key: 'backlog', label: t('adminOpsDashboard.reviewBacklog'), value: metrics7d.value?.total_pending ?? '—' },
  {
    key: 'avgHours',
    label: t('adminOpsDashboard.avgResponseHours'),
    value: metrics7d.value?.avg_response_hours_7d != null ? `${metrics7d.value.avg_response_hours_7d} ${t('adminOpsDashboard.hoursUnit')}` : '—',
  },
])

const slaTagType = computed<'success' | 'danger' | 'info'>(() => {
  if (metrics7d.value?.sla_met === true) return 'success'
  if (metrics7d.value?.sla_met === false) return 'danger'
  return 'info'
})

const slaText = computed(() => {
  if (metrics7d.value?.sla_met === true) return t('adminOpsDashboard.slaMet', { hours: metrics7d.value?.sla_target_hours ?? '—' })
  if (metrics7d.value?.sla_met === false) return t('adminOpsDashboard.slaMissed', { hours: metrics7d.value?.sla_target_hours ?? '—' })
  return t('adminOpsDashboard.slaUnknown')
})

const agreementRateText = computed(() => {
  const rate = overview.value?.feedback?.agreement_rate_7d
  return rate == null ? '—' : `${(rate * 100).toFixed(1)}%`
})

const killSwitchPaused = computed(() => overview.value?.kill_switch?.paused === true)

const killSwitchSource = computed(() => {
  const source = overview.value?.kill_switch?.source
  if (source === 'redis') return t('adminOpsDashboard.sourceRedis')
  if (source === 'memory') return t('adminOpsDashboard.sourceMemory')
  if (source === 'unavailable') return t('adminOpsDashboard.sourceUnavailable')
  return '—'
})

const STATUS_LABEL_KEYS: Record<string, string> = {
  pending: 'adminOpsDashboard.statusPending',
  in_review: 'adminOpsDashboard.statusInReview',
  resolved: 'adminOpsDashboard.statusResolved',
  active: 'adminOpsDashboard.statusActive',
  inactive: 'adminOpsDashboard.statusInactive',
  takedown: 'adminOpsDashboard.statusTakedown',
  pending_review: 'adminOpsDashboard.statusPendingReview',
  detected: 'adminOpsDashboard.statusDetected',
  reviewed: 'adminOpsDashboard.statusReviewed',
  escalated: 'adminOpsDashboard.statusEscalated',
}

function statusLabel(status: string) {
  const key = STATUS_LABEL_KEYS[status]
  return key ? t(key) : status
}

function hasEntries(value: Record<string, number> | null | undefined) {
  return !!value && Object.keys(value).length > 0
}

function formatDateTime(value: string | null) {
  if (!value) return '—'
  const date = new Date(value.endsWith('Z') ? value : `${value}Z`)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(locale.value)
}

async function load() {
  loading.value = true
  pageError.value = ''
  try {
    const [overviewRes, dayRes, weekRes, statsRes] = await Promise.all([
      opsDashboardApi.overview(),
      opsDashboardApi.reviewMetrics(1),
      opsDashboardApi.reviewMetrics(7),
      adminApi.getAdminStats(),
    ])
    overview.value = overviewRes
    metrics24h.value = dayRes
    metrics7d.value = weekRes
    adminStats.value = statsRes
    lastLoadedAt.value = new Date().toISOString()
  } catch (error) {
    pageError.value = normalizeHttpErrorInfo(error, t('adminOpsDashboard.loadFailed')).detail
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped lang="scss">
.ops-dashboard-page { padding: var(--spacing-md); display: flex; flex-direction: column; gap: var(--spacing-md); }
.page-header { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--spacing-md); }
.page-header h2 { margin: 0 0 0.35rem; }
.page-header p { margin: 0; color: var(--text-secondary); font-size: var(--font-size-small); }
.header-actions { display: flex; align-items: center; gap: var(--spacing-sm); }
.last-updated { color: var(--text-secondary); font-size: var(--font-size-extra-small); }
.load-error { margin: 0; }
.dashboard-body { display: flex; flex-direction: column; gap: var(--spacing-md); min-height: 200px; }
.stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: var(--spacing-sm); }
.stat-grid--compact { grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); }
.stat-card { display: flex; flex-direction: column; gap: var(--spacing-xs); padding: var(--spacing-sm); border-radius: var(--radius-lg); background: var(--bg-secondary); }
.stat-label { color: var(--text-secondary); font-size: var(--font-size-extra-small); }
.stat-value { color: var(--text-primary); font-size: var(--font-size-xl); font-family: var(--font-family-display); }
.metric-foot { display: flex; align-items: center; gap: var(--spacing-sm); margin-top: var(--spacing-sm); }
.metric-hint { color: var(--text-secondary); font-size: var(--font-size-extra-small); }
.two-column { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: var(--spacing-md); }
.distribution { margin-top: var(--spacing-sm); display: flex; flex-direction: column; gap: var(--spacing-xs); }
.distribution-title { color: var(--text-secondary); font-size: var(--font-size-extra-small); }
.tag-row { display: flex; flex-wrap: wrap; gap: var(--spacing-xs); }
@media (max-width: 768px) {
  .page-header { flex-direction: column; }
}
</style>
