<!-- frontend/src/views/admin/AdminReportsPage.vue -->
<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { reportsApi, type ReportTemplate, type PdfJobItem, type UserRiskReportRequest, type RiskTrendItem, type BatchExportRequest, type ExcelJobStatus } from '@/api/reportsApi'
import { showHttpFeedback } from '@/utils/httpFeedback'
import { normalizeHttpErrorInfo } from '@/utils/httpError'
import { isTerminalStatus, validateBatchExcelInput } from './utils/reportsUtils'
import { downloadBlob } from '@/utils/exportUtils'

const { t } = useI18n()
const templates = ref<ReportTemplate[]>([])
const jobs = ref<PdfJobItem[]>([])
// 后端 UserRiskReportRequest: risk_level 为字符串, risk_trend 为 [{date, score, level}]
const pdfForm = ref<UserRiskReportRequest>({ user_id: 0, user_name: '', risk_level: '0', risk_trend: [], recommendations: [] })
const generating = ref(false)
const pollingTimer = ref<ReturnType<typeof setInterval> | null>(null)
const currentJob = ref<{ job_id: string; status: string; progress: number } | null>(null)
const excelInput = ref('[]')
const excelCols = ref<string[]>([])
const excelFilename = ref('batch-export.xlsx')
// PERF-P1-005：Excel 异步导出任务状态
const excelCreating = ref(false)
const excelJob = ref<ExcelJobStatus | null>(null)
const excelError = ref('')
const excelPollingTimer = ref<ReturnType<typeof setInterval> | null>(null)

const riskLevelNum = computed({
  get: () => Number(pdfForm.value.risk_level) || 0,
  set: (v: number) => { pdfForm.value.risk_level = String(v) },
})

const trendText = computed({
  get: () => JSON.stringify(pdfForm.value.risk_trend),
  set: (val: string) => {
    try {
      const parsed = JSON.parse(val)
      pdfForm.value.risk_trend = Array.isArray(parsed) ? (parsed as RiskTrendItem[]) : []
    } catch {
      pdfForm.value.risk_trend = []
    }
  },
})

const trendPlaceholder = '[{"date":"2026-07-01","score":3.2,"level":"medium"}]'

const recommendationsText = computed({
  get: () => pdfForm.value.recommendations.join(', '),
  set: (val: string) => { pdfForm.value.recommendations = val.split(',').map((s) => s.trim()).filter(Boolean) },
})

const excelColsText = computed({
  get: () => excelCols.value.join(','),
  set: (val: string) => { excelCols.value = val.split(',').map((s) => s.trim()).filter(Boolean) },
})

const excelStatusLabel = computed(() => {
  const status = excelJob.value?.status
  if (status === 'queued') return t('reports.excelStatusQueued')
  if (status === 'running') return t('reports.excelStatusRunning')
  if (status === 'completed') return t('reports.excelStatusCompleted')
  if (status === 'failed') return t('reports.excelStatusFailed')
  return ''
})

const excelStatusTagType = computed<'info' | 'warning' | 'success' | 'danger'>(() => {
  const status = excelJob.value?.status
  if (status === 'running') return 'warning'
  if (status === 'completed') return 'success'
  if (status === 'failed') return 'danger'
  return 'info'
})

// P2-32：改调 SSOT（原实现是同步 revoke —— M-29 修复的缺陷在此复现）
function triggerBlobDownload(blob: Blob, filename: string) {
  downloadBlob(blob, filename)
}

async function loadTemplates() {
  try {
    const res = await reportsApi.listReportTemplates()
    templates.value = res.templates
  } catch (e) { showHttpFeedback(e, t('common.loadFailed')) }
}

async function loadJobs() {
  try {
    const res = await reportsApi.listPdfJobs()
    jobs.value = res.jobs
  } catch (e) { showHttpFeedback(e, t('common.loadFailed')) }
}

function stopPolling() {
  if (pollingTimer.value) { clearInterval(pollingTimer.value); pollingTimer.value = null }
}

async function pollJobStatus(jobId: string) {
  try {
    const s = await reportsApi.getPdfJobStatus(jobId)
    currentJob.value = { job_id: jobId, status: s.status, progress: s.progress }
    if (isTerminalStatus(s.status)) {
      stopPolling()
      if (s.status === 'completed') ElMessage.success(t('reports.pdfReady'))
      await loadJobs()
    }
  } catch (e) { stopPolling(); showHttpFeedback(e, t('common.loadFailed')) }
}

function startPolling(jobId: string) {
  stopPolling()
  // ISS-162 修复：轮询间隔由 2s 调整为 5s，避免过短间隔造成不必要的服务端负载
  pollingTimer.value = setInterval(() => pollJobStatus(jobId), 5000)
}

async function generateSync() {
  generating.value = true
  try {
    const blob = await reportsApi.generateUserRiskPdfSync(pdfForm.value)
    triggerBlobDownload(blob, `user-risk-${pdfForm.value.user_id}.pdf`)
    ElMessage.success(t('common.exportSuccess'))
  } catch (e) { showHttpFeedback(e, t('common.exportFailed')) }
  finally { generating.value = false }
}

async function generateAsync() {
  generating.value = true
  try {
    const res = await reportsApi.generateUserRiskPdfAsync(pdfForm.value)
    currentJob.value = { job_id: res.job_id, status: res.status, progress: 0 }
    startPolling(res.job_id)
    ElMessage.info(t('reports.pdfGenerating'))
  } catch (e) { showHttpFeedback(e, t('common.exportFailed')) }
  finally { generating.value = false }
}

async function downloadJob(jobId: string) {
  try {
    const blob = await reportsApi.downloadPdf(jobId)
    triggerBlobDownload(blob, `${jobId}.pdf`)
  } catch (e) { showHttpFeedback(e, t('common.exportFailed')) }
}

async function exportExcel() {
  const payload = buildExcelPayload()
  if (!payload) return
  try {
    const blob = await reportsApi.batchExportExcel(payload)
    triggerBlobDownload(blob, excelFilename.value)
    ElMessage.success(t('common.exportSuccess'))
  } catch (e) { showHttpFeedback(e, t('common.exportFailed')) }
}

/** 校验并组装同步/异步导出共用的请求体 */
function buildExcelPayload(): BatchExportRequest | null {
  const v = validateBatchExcelInput(excelInput.value)
  if (!v.ok) { ElMessage.warning(v.error || ''); return null }
  if (excelCols.value.length > 50) { ElMessage.warning(t('reports.columnsLimit')); return null }
  return {
    // 后端 BatchExportRequest.data 每项需 {data: {...}} 包装
    data: (v.data as Record<string, unknown>[]).map((d) => ({ data: d })),
    columns: excelCols.value,
    filename: excelFilename.value,
  }
}

function stopExcelPolling() {
  if (excelPollingTimer.value) {
    clearInterval(excelPollingTimer.value)
    excelPollingTimer.value = null
  }
}

async function pollExcelJob(jobId: string) {
  try {
    const status = await reportsApi.getExcelJobStatus(jobId)
    excelJob.value = status
    if (isTerminalStatus(status.status)) {
      stopExcelPolling()
      if (status.status === 'completed') {
        ElMessage.success(t('reports.excelReady'))
      } else {
        excelError.value = status.error || t('reports.excelFailed')
      }
    }
  } catch (e) {
    stopExcelPolling()
    excelError.value = normalizeHttpErrorInfo(e, t('reports.excelStatusLoadFailed')).detail
  }
}

function startExcelPolling(jobId: string) {
  stopExcelPolling()
  // 与 PDF 轮询一致使用 5s，避免过短间隔造成服务端压力
  excelPollingTimer.value = setInterval(() => { void pollExcelJob(jobId) }, 5000)
}

async function createAsyncExcel() {
  const payload = buildExcelPayload()
  if (!payload) return
  excelCreating.value = true
  excelError.value = ''
  stopExcelPolling()
  try {
    const res = await reportsApi.createBatchExportExcelAsync(payload)
    excelJob.value = {
      id: res.job_id,
      status: 'queued',
      filename: payload.filename || 'batch-export.xlsx',
      progress: 0,
      created_at: new Date().toISOString(),
    }
    startExcelPolling(res.job_id)
    ElMessage.info(t('reports.excelQueued'))
  } catch (e) {
    excelError.value = normalizeHttpErrorInfo(e, t('common.exportFailed')).detail
    showHttpFeedback(e, t('common.exportFailed'))
  } finally {
    excelCreating.value = false
  }
}

async function downloadAsyncExcel() {
  const job = excelJob.value
  if (!job || job.status !== 'completed') return
  try {
    const blob = await reportsApi.downloadExcelJob(job.id)
    const filename = job.filename.endsWith('.xlsx') ? job.filename : `${job.filename}.xlsx`
    triggerBlobDownload(blob, filename)
  } catch (e) { showHttpFeedback(e, t('common.exportFailed')) }
}

onMounted(() => { loadTemplates(); loadJobs() })
onUnmounted(() => { stopPolling(); stopExcelPolling() })
</script>

<template>
  <div class="admin-reports-page">
    <el-card class="templates-card">
      <template #header>
        {{ t('reports.templates') }}
      </template>
      <el-row :gutter="12">
        <el-col
          v-for="tp in templates"
          :key="tp.name"
          :span="6"
        >
          <el-card shadow="hover">
            <h4>{{ tp.name }}</h4>
            <p>{{ tp.description }}</p>
            <el-tag size="small">
              {{ tp.formats.join('/') }}
            </el-tag>
          </el-card>
        </el-col>
      </el-row>
    </el-card>

    <el-card class="pdf-card">
      <template #header>
        {{ t('reports.generatePdf') }}
      </template>
      <el-form
        :model="pdfForm"
        label-width="120px"
      >
        <el-form-item :label="t('reports.userId')">
          <el-input-number
            v-model="pdfForm.user_id"
            :min="1"
          />
        </el-form-item>
        <el-form-item :label="t('reports.userName')">
          <el-input v-model="pdfForm.user_name" />
        </el-form-item>
        <el-form-item :label="t('reports.riskLevel')">
          <el-input-number
            v-model="riskLevelNum"
            :min="0"
            :max="4"
          />
        </el-form-item>
        <el-form-item :label="t('reports.riskTrend')">
          <el-input
            v-model="trendText"
            type="textarea"
            :rows="2"
            :placeholder="trendPlaceholder"
          />
        </el-form-item>
        <el-form-item :label="t('reports.recommendations')">
          <el-input
            v-model="recommendationsText"
            type="textarea"
            :placeholder="t('reports.commaSeparated')"
          />
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            :loading="generating"
            @click="generateSync"
          >
            {{ t('reports.syncGenerate') }}
          </el-button>
          <el-button
            :loading="generating"
            @click="generateAsync"
          >
            {{ t('reports.asyncGenerate') }}
          </el-button>
        </el-form-item>
      </el-form>
      <el-progress
        v-if="currentJob"
        :percentage="currentJob.progress"
        :status="currentJob.status === 'failed' ? 'exception' : 'success'"
        :aria-label="t('common.progressAria', { label: t('reports.progress'), percent: currentJob.progress })"
      />
      <el-button
        v-if="currentJob?.status === 'completed'"
        type="success"
        @click="downloadJob(currentJob.job_id)"
      >
        {{ t('common.download') }}
      </el-button>
    </el-card>

    <el-card class="jobs-card">
      <template #header>
        {{ t('reports.jobList') }}
      </template>
      <el-table
        :data="jobs"
        stripe
      >
        <el-table-column
          prop="id"
          :label="t('reports.jobId')"
        />
        <el-table-column
          prop="status"
          :label="t('reports.status')"
        />
        <el-table-column
          prop="progress"
          :label="t('reports.progress')"
        >
          <template #default="{ row }">
            <el-progress
              :percentage="row.progress"
              :aria-label="t('common.progressAria', { label: t('reports.progress'), percent: row.progress })"
            />
          </template>
        </el-table-column>
        <el-table-column
          prop="created_at"
          :label="t('reports.createdAt')"
        />
        <el-table-column :label="t('common.actions')">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'completed'"
              size="small"
              type="success"
              @click="downloadJob(row.id)"
            >
              {{ t('common.download') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card class="excel-card">
      <template #header>
        {{ t('reports.batchExcel') }}
      </template>
      <el-input
        v-model="excelInput"
        type="textarea"
        :rows="6"
        :placeholder="t('reports.placeholderJson')"
      />
      <el-input
        v-model="excelColsText"
        :placeholder="t('reports.excelColsPlaceholder')"
        style="margin-top: 8px"
      />
      <el-input
        v-model="excelFilename"
        :placeholder="t('reports.excelFilenamePlaceholder')"
        style="margin-top: 8px"
      />
      <el-button
        type="primary"
        style="margin-top: 8px"
        @click="exportExcel"
      >
        {{ t('common.export') }}
      </el-button>
      <el-button
        type="primary"
        plain
        style="margin-top: 8px"
        :loading="excelCreating"
        @click="createAsyncExcel"
      >
        {{ t('reports.asyncExportExcel') }}
      </el-button>

      <!-- PERF-P1-005：异步导出进度 / 失败重试 / 完成下载 -->
      <div
        v-if="excelJob"
        class="excel-job"
      >
        <div class="excel-job-head">
          <el-tag
            size="small"
            :type="excelStatusTagType"
          >
            {{ excelStatusLabel }}
          </el-tag>
          <span class="excel-job-name">{{ excelJob.filename }}</span>
          <el-button
            v-if="excelJob.status === 'completed'"
            size="small"
            type="success"
            @click="downloadAsyncExcel"
          >
            {{ t('common.download') }}
          </el-button>
          <el-button
            v-if="excelJob.status === 'failed'"
            size="small"
            @click="createAsyncExcel"
          >
            {{ t('common.retry') }}
          </el-button>
        </div>
        <el-progress
          :percentage="excelJob.progress ?? 0"
          :status="excelJob.status === 'failed' ? 'exception' : undefined"
          :aria-label="t('common.progressAria', { label: t('reports.batchExcel'), percent: excelJob.progress ?? 0 })"
        />
        <el-alert
          v-if="excelJob.status === 'failed' && (excelJob.error || excelError)"
          :title="excelJob.error || excelError"
          type="error"
          :closable="false"
          show-icon
        />
        <el-alert
          v-else-if="excelError"
          :title="excelError"
          type="error"
          :closable="false"
          show-icon
        />
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.admin-reports-page { display: flex; flex-direction: column; gap: 16px; }
.excel-job { margin-top: 12px; display: flex; flex-direction: column; gap: 8px; }
.excel-job-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.excel-job-name { color: var(--text-secondary); font-size: var(--font-size-extra-small); }
</style>
