<!-- frontend/src/views/admin/AdminContentGovernancePage.vue -->
<template>
  <div class="content-governance-page">
    <ListPageScaffold
      :title="t('adminContentGovernance.title')"
      :loading="loading"
      :empty="!loading && filteredRows.length === 0"
      :error-message="pageError"
      :empty-text="t('adminContentGovernance.empty')"
      @retry="fetchData"
    >
      <template #header-extra>
        <div class="history-lookup">
          <el-input
            v-model="historyLookupId"
            class="history-input"
            clearable
            :placeholder="t('adminContentGovernance.historyLookupPlaceholder')"
            @keyup.enter="openHistoryById"
          />
          <el-button
            :disabled="!historyLookupValid"
            @click="openHistoryById"
          >
            {{ t('adminContentGovernance.viewHistory') }}
          </el-button>
        </div>
      </template>

      <template #filters>
        <FilterBar
          @search="handleSearch"
          @reset="handleReset"
        >
          <el-form-item :label="t('adminContentGovernance.filterStatus')">
            <el-select
              v-model="filters.status"
              clearable
              :placeholder="t('adminContentGovernance.filterAll')"
              style="width: 180px"
            >
              <el-option
                :label="t('adminContentGovernance.statusPendingReview')"
                value="pending_review"
              />
              <el-option
                :label="t('adminContentGovernance.statusOverdue')"
                value="active"
              />
            </el-select>
          </el-form-item>
          <el-form-item>
            <span class="filter-hint">{{ t('adminContentGovernance.filterHint') }}</span>
          </el-form-item>
        </FilterBar>
      </template>

      <PageTable
        :loading="loading"
        :data="filteredRows"
        :total="total"
        :page="page"
        :page-size="pageSize"
        @update:page="onPageChange"
        @update:page-size="onPageSizeChange"
      >
        <el-table-column
          v-if="!isMobile"
          prop="id"
          :label="t('adminContentGovernance.colId')"
          width="76"
        />
        <el-table-column
          :label="t('adminContentGovernance.colContent')"
          min-width="240"
        >
          <template #default="{ row }">
            <div class="content-title">
              {{ row.title || t('adminContentGovernance.untitled') }}
            </div>
            <div class="content-meta">
              {{ contentMeta(row) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column
          :label="t('adminContentGovernance.colStatus')"
          width="120"
        >
          <template #default="{ row }">
            <el-tag
              size="small"
              :type="statusTagType(row.status)"
            >
              {{ statusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          :label="t('adminContentGovernance.colRisk')"
          min-width="190"
        >
          <template #default="{ row }">
            <el-tag
              size="small"
              :type="riskTagType(row.needs_review_reason)"
            >
              {{ riskLabel(row.needs_review_reason) }}
            </el-tag>
            <span
              v-if="row.needs_review_reason === 'overdue_for_review' && row.days_since_creation != null"
              class="risk-days"
            >
              {{ t('adminContentGovernance.overdueDays', { days: row.days_since_creation }) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column
          v-if="!isMobile"
          :label="t('adminContentGovernance.colCreatedAt')"
          min-width="170"
        >
          <template #default="{ row }">
            {{ formatDateTime(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column
          v-if="canManage"
          :label="t('common.actions')"
          width="220"
          :fixed="isMobile ? false : 'right'"
        >
          <template #default="{ row }">
            <el-button
              v-if="row.status !== 'takedown'"
              link
              type="primary"
              @click="openAction(row, 'review')"
            >
              {{ t('adminContentGovernance.actionReview') }}
            </el-button>
            <el-button
              v-if="row.status !== 'takedown'"
              link
              type="danger"
              @click="openAction(row, 'takedown')"
            >
              {{ t('adminContentGovernance.actionTakedown') }}
            </el-button>
            <el-button
              v-if="row.status === 'takedown'"
              link
              type="success"
              @click="openAction(row, 'restore')"
            >
              {{ t('adminContentGovernance.actionRestore') }}
            </el-button>
            <el-button
              link
              type="info"
              @click="openHistory(row)"
            >
              {{ t('adminContentGovernance.actionHistory') }}
            </el-button>
          </template>
        </el-table-column>
        <el-table-column
          v-else
          :label="t('common.actions')"
          width="130"
          :fixed="isMobile ? false : 'right'"
        >
          <template #default="{ row }">
            <el-button
              link
              type="info"
              @click="openHistory(row)"
            >
              {{ t('adminContentGovernance.actionHistory') }}
            </el-button>
          </template>
        </el-table-column>
      </PageTable>
    </ListPageScaffold>

    <el-dialog
      v-model="actionVisible"
      :title="actionTitle"
      width="560px"
      destroy-on-close
    >
      <el-alert
        :title="actionAlert"
        type="warning"
        :closable="false"
        show-icon
        class="action-alert"
      />
      <el-form
        v-if="actionType === 'review'"
        label-width="140px"
        @submit.prevent
      >
        <el-form-item
          :label="t('adminContentGovernance.reviewerNote')"
          required
        >
          <el-input
            v-model="reviewNote"
            type="textarea"
            :rows="3"
            maxlength="500"
            show-word-limit
            :placeholder="t('adminContentGovernance.reviewerNotePlaceholder')"
          />
        </el-form-item>
        <el-form-item :label="t('adminContentGovernance.reviewCycleDays')">
          <el-input-number
            v-model="reviewCycleDays"
            :min="7"
            :max="365"
            :step="1"
          />
          <span class="form-hint">{{ t('adminContentGovernance.reviewCycleHint') }}</span>
        </el-form-item>
      </el-form>
      <el-form
        v-else
        label-width="140px"
        @submit.prevent
      >
        <el-form-item
          :label="t('adminContentGovernance.reason')"
          required
        >
          <el-input
            v-model="reason"
            type="textarea"
            :rows="3"
            maxlength="500"
            show-word-limit
            :placeholder="t('adminContentGovernance.reasonPlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="actionVisible = false">
          {{ t('common.cancel') }}
        </el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="submitAction"
        >
          {{ t('common.confirm') }}
        </el-button>
      </template>
    </el-dialog>

    <el-drawer
      v-model="historyVisible"
      :title="historyTitle"
      size="520px"
      destroy-on-close
    >
      <div
        v-loading="historyLoading"
        class="history-body"
      >
        <el-alert
          v-if="historyError"
          :title="historyError"
          type="error"
          :closable="false"
          show-icon
        />
        <el-empty
          v-else-if="!historyLoading && history.length === 0"
          :description="t('adminContentGovernance.historyEmpty')"
        />
        <el-timeline v-else>
          <el-timeline-item
            v-for="item in history"
            :key="item.id"
            :timestamp="formatDateTime(item.created_at)"
            placement="top"
          >
            <div class="history-item-head">
              <el-tag
                size="small"
                :type="historyActionTagType(item.action)"
              >
                {{ historyActionLabel(item.action) }}
              </el-tag>
              <span class="history-operator">
                {{ t('adminContentGovernance.operator', { id: item.operator_id ?? '—', role: item.operator_role || '—' }) }}
              </span>
            </div>
            <div class="history-detail">
              {{ formatHistoryDetail(item.detail) }}
            </div>
          </el-timeline-item>
        </el-timeline>
      </div>
      <template
        v-if="canManage"
        #footer
      >
        <div class="history-actions">
          <el-button
            type="primary"
            @click="openActionFromHistory('review')"
          >
            {{ t('adminContentGovernance.actionReview') }}
          </el-button>
          <el-button
            type="danger"
            @click="openActionFromHistory('takedown')"
          >
            {{ t('adminContentGovernance.actionTakedown') }}
          </el-button>
          <el-button
            type="success"
            @click="openActionFromHistory('restore')"
          >
            {{ t('adminContentGovernance.actionRestore') }}
          </el-button>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
defineOptions({ name: 'AdminContentGovernancePage' })

import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { contentGovernanceApi, type ContentHistoryItem, type PendingContentItem } from '@/api/contentGovernance'
import PageTable from '@/components/common/PageTable.vue'
import FilterBar from '@/components/common/FilterBar.vue'
import ListPageScaffold from '@/components/common/ListPageScaffold.vue'
import { useListQuery } from '@/composables/useListQuery'
import { useAuthStore } from '@/stores/auth'
import { isAdminRole } from '@/utils/roles'
import { normalizeHttpErrorInfo } from '@/utils/httpError'
import { showHttpFeedback } from '@/utils/httpFeedback'
import { useBreakpoint } from '@/composables/useBreakpoint'

type ActionType = 'review' | 'takedown' | 'restore'

const { t, locale } = useI18n()
const auth = useAuthStore()
// R14 移动端：小屏隐藏 ID/创建时间并取消操作列固定，避免固定列遮住内容摘要
const { isMobile } = useBreakpoint()
// 路由守卫已拦截非管理员；页面内再收一道，避免按钮误渲染
const canManage = computed(() => isAdminRole(auth.role))

const page = ref(1)
const pageSize = ref(20)
const filters = reactive<{ status: string }>({ status: '' })

const { rows, total, loading, error: pageError, run: fetchData } = useListQuery<PendingContentItem>({
  fetcher: () => contentGovernanceApi.listPending({ page: page.value, page_size: pageSize.value }),
  onError: (error) => normalizeHttpErrorInfo(error, t('adminContentGovernance.loadFailed')).detail,
  immediate: false,
})

// 后端 /pending 仅支持 page/page_size，状态筛选在前端对当前页数据生效（页面有提示）
const filteredRows = computed(() => {
  if (!filters.status) return rows.value
  return rows.value.filter((item) => item.status === filters.status)
})

const actionVisible = ref(false)
const actionType = ref<ActionType>('review')
const actionTarget = ref<PendingContentItem | null>(null)
const reviewNote = ref('')
const reviewCycleDays = ref(90)
const reason = ref('')
const submitting = ref(false)

const actionTitle = computed(() => {
  const keys: Record<ActionType, string> = {
    review: 'adminContentGovernance.reviewTitle',
    takedown: 'adminContentGovernance.takedownTitle',
    restore: 'adminContentGovernance.restoreTitle',
  }
  const target = actionTarget.value
  return `${t(keys[actionType.value])}${target ? ` · #${target.id}` : ''}`
})

const actionAlert = computed(() => {
  const keys: Record<ActionType, string> = {
    review: 'adminContentGovernance.reviewAlert',
    takedown: 'adminContentGovernance.takedownAlert',
    restore: 'adminContentGovernance.restoreAlert',
  }
  return t(keys[actionType.value])
})

const historyVisible = ref(false)
const historyLoading = ref(false)
const historyError = ref('')
const historyContentId = ref<number | null>(null)
const history = ref<ContentHistoryItem[]>([])
const historyLookupId = ref('')
const historyLookupValid = computed(() => /^\d+$/.test(historyLookupId.value.trim()) && Number(historyLookupId.value.trim()) > 0)
const historyTitle = computed(() => t('adminContentGovernance.historyTitle', { id: historyContentId.value ?? '—' }))

function statusLabel(status: string | null) {
  if (status === 'pending_review') return t('adminContentGovernance.statusPendingReview')
  if (status === 'active') return t('adminContentGovernance.statusActive')
  if (status === 'takedown') return t('adminContentGovernance.statusTakedown')
  if (status === 'inactive') return t('adminContentGovernance.statusInactive')
  return status || '—'
}

function statusTagType(status: string | null): 'warning' | 'success' | 'danger' | 'info' {
  if (status === 'pending_review') return 'warning'
  if (status === 'active') return 'success'
  if (status === 'takedown') return 'danger'
  return 'info'
}

function riskTagType(reasonValue: string | null): 'warning' | 'danger' | 'info' {
  if (reasonValue === 'overdue_for_review') return 'danger'
  if (reasonValue === 'pending_review') return 'warning'
  return 'info'
}

function riskLabel(reasonValue: string | null) {
  if (reasonValue === 'overdue_for_review') return t('adminContentGovernance.reasonOverdue')
  if (reasonValue === 'pending_review') return t('adminContentGovernance.reasonPendingReview')
  return t('adminContentGovernance.reasonUnknown')
}

function contentMeta(row: unknown) {
  const item = row as PendingContentItem
  const parts = [item.content_type, item.category].filter(Boolean)
  return parts.length > 0 ? parts.join(' · ') : t('adminContentGovernance.categoryUnknown')
}

function formatDateTime(value: string | null) {
  if (!value) return '—'
  const date = new Date(value.endsWith('Z') ? value : `${value}Z`)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(locale.value)
}

function historyActionLabel(action: string) {
  if (action === 'content.review') return t('adminContentGovernance.actionReview')
  if (action === 'content.takedown') return t('adminContentGovernance.actionTakedown')
  if (action === 'content.restore') return t('adminContentGovernance.actionRestore')
  return action
}

function historyActionTagType(action: string): 'primary' | 'danger' | 'success' | 'info' {
  if (action === 'content.takedown') return 'danger'
  if (action === 'content.restore') return 'success'
  if (action === 'content.review') return 'primary'
  return 'info'
}

function formatHistoryDetail(detail: string | null) {
  if (!detail) return t('adminContentGovernance.historyNoDetail')
  try {
    const parsed = JSON.parse(detail) as Record<string, unknown>
    if (parsed && typeof parsed === 'object') {
      const entries = Object.entries(parsed)
        .filter(([, value]) => value !== null && value !== undefined && value !== '')
        .map(([key, value]) => `${key}: ${typeof value === 'object' ? JSON.stringify(value) : String(value)}`)
      if (entries.length > 0) return entries.join(' · ')
    }
  } catch {
    // 非 JSON 详情按原文展示
  }
  return detail
}

function handleSearch() {
  page.value = 1
  void fetchData()
}

function handleReset() {
  filters.status = ''
  page.value = 1
  void fetchData()
}

function onPageChange(value: number) {
  page.value = value
  void fetchData()
}

function onPageSizeChange(value: number) {
  pageSize.value = value
  page.value = 1
  void fetchData()
}

function openAction(row: unknown, type: ActionType) {
  if (!canManage.value) return
  actionTarget.value = row as PendingContentItem
  actionType.value = type
  reviewNote.value = ''
  reviewCycleDays.value = 90
  reason.value = ''
  actionVisible.value = true
}

function ensureReason() {
  if (!reason.value.trim()) {
    ElMessage.warning(t('adminContentGovernance.reasonRequired'))
    return false
  }
  return true
}

async function submitAction() {
  const target = actionTarget.value
  if (!target || !canManage.value) return
  if (actionType.value === 'review') {
    if (!reviewNote.value.trim()) {
      ElMessage.warning(t('adminContentGovernance.reviewerNoteRequired'))
      return
    }
  } else if (!ensureReason()) {
    return
  }

  submitting.value = true
  try {
    if (actionType.value === 'review') {
      await contentGovernanceApi.review(target.id, {
        reviewer_note: reviewNote.value.trim(),
        review_cycle_days: reviewCycleDays.value,
      })
      ElMessage.success(t('adminContentGovernance.reviewSuccess'))
    } else if (actionType.value === 'takedown') {
      await contentGovernanceApi.takedown(target.id, { reason: reason.value.trim() })
      ElMessage.success(t('adminContentGovernance.takedownSuccess'))
    } else {
      await contentGovernanceApi.restore(target.id, { reason: reason.value.trim() })
      ElMessage.success(t('adminContentGovernance.restoreSuccess'))
    }
    actionVisible.value = false
    // 操作成功后刷新；若当前页被清空则回退一页
    if (rows.value.length <= 1 && page.value > 1) page.value -= 1
    await fetchData()
    // 若从历史抽屉发起操作，同步刷新历史，便于立即核对审计记录
    if (historyVisible.value && historyContentId.value === target.id) {
      await loadHistory(target.id)
    }
  } catch (error) {
    showHttpFeedback(error, t('adminContentGovernance.actionFailed'))
  } finally {
    submitting.value = false
  }
}

async function openHistory(row: unknown) {
  const item = row as PendingContentItem
  historyContentId.value = item.id
  historyVisible.value = true
  await loadHistory(item.id)
}

async function openHistoryById() {
  if (!historyLookupValid.value) return
  historyContentId.value = Number(historyLookupId.value.trim())
  historyVisible.value = true
  await loadHistory(historyContentId.value)
}

async function loadHistory(contentId: number) {
  historyLoading.value = true
  historyError.value = ''
  history.value = []
  try {
    const res = await contentGovernanceApi.history(contentId)
    history.value = res.history ?? []
  } catch (error) {
    historyError.value = normalizeHttpErrorInfo(error, t('adminContentGovernance.historyLoadFailed')).detail
  } finally {
    historyLoading.value = false
  }
}

function openActionFromHistory(type: ActionType) {
  if (historyContentId.value == null) return
  // 历史入口只知道 content_id，状态交由后端校验（4xx 会在页面明确提示）
  openAction(
    {
      id: historyContentId.value,
      title: null,
      content_type: null,
      category: null,
      status: null,
      created_at: null,
      needs_review_reason: null,
      days_since_creation: null,
    },
    type
  )
}

onMounted(fetchData)
</script>

<style scoped lang="scss">
.content-governance-page { padding: var(--spacing-md); }
.history-lookup { display: flex; gap: var(--spacing-xs); align-items: center; }
.history-input { width: 190px; }
.filter-hint { color: var(--text-secondary); font-size: var(--font-size-extra-small); }
.content-title { font-weight: var(--font-weight-semibold); }
.content-meta { color: var(--text-secondary); font-size: var(--font-size-extra-small); }
.risk-days { margin-left: var(--spacing-xs); color: var(--danger-color); font-size: var(--font-size-extra-small); }
.action-alert { margin-bottom: var(--spacing-md); }
.form-hint { margin-left: var(--spacing-sm); color: var(--text-secondary); font-size: var(--font-size-extra-small); }
.history-body { min-height: 200px; }
.history-item-head { display: flex; align-items: center; gap: var(--spacing-sm); }
.history-operator { color: var(--text-secondary); font-size: var(--font-size-extra-small); }
.history-detail { margin-top: var(--spacing-xs); color: var(--text-regular); font-size: var(--font-size-small); word-break: break-word; }
.history-actions { display: flex; justify-content: flex-end; gap: var(--spacing-xs); }
@media (max-width: 768px) {
  .history-lookup { flex-wrap: wrap; }
  .history-input { width: 100%; }
}
</style>
