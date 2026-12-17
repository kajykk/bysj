// frontend/src/api/reportsApi.ts
import request, { LONG_RUNNING_API_TIMEOUT_MS, dedupedGet, requestData } from './request'

export interface RiskTrendItem {
  date: string
  score: number
  level: string
}

export interface UserRiskReportRequest {
  user_id: number
  user_name: string
  risk_level: string
  risk_trend: RiskTrendItem[]
  recommendations: string[]
}

export interface ReportTemplate {
  // M-FIX-003: 与后端 REPORT_TEMPLATES (reports.py:42-71) 对齐:
  // id/name/description/formats[]/permissions[]，无 format/required_permission
  id: string
  name: string
  description: string
  formats: string[]
  permissions: string[]
}

export interface PdfJobStatus {
  // M-FIX-003: 兼容进程内 PdfJobStore (id) 与 celery 变体 (job_id) 两种键
  id?: string
  job_id?: string
  status: 'queued' | 'running' | 'completed' | 'failed'
  progress: number
  message?: string
  error?: string
}

export interface PdfJobItem {
  id: string
  job_id?: string
  user_name?: string
  status: string
  progress: number
  created_at: string
  error?: string | null
}

export interface BatchExportDataItem {
  data: Record<string, unknown>
}

export interface BatchExportRequest {
  data: BatchExportDataItem[]
  columns?: string[]
  filters?: Record<string, unknown>
  filename?: string
}

/** PERF-P1-005：Excel 异步导出任务（字段与后端 ExcelJob.to_status_dict 对齐） */
export interface ExcelJobStatus {
  id: string
  status: 'queued' | 'running' | 'completed' | 'failed'
  filename: string
  progress: number
  created_at: string
  started_at?: string | null
  completed_at?: string | null
  error?: string | null
  file_size?: number
  row_count?: number
  column_count?: number
}

export interface ExcelJobCreateResult {
  job_id: string
  status: string
  message?: string
}

export interface UserRiskExportJson {
  days: number
  direction?: string
  points?: unknown[]
  [k: string]: unknown
}

export const reportsApi = {
  // 用户侧导出（report/trend 复用 userRiskApi）
  exportUserRiskPdf: (days = 90) =>
    dedupedGet<Blob>('/user/risk/export', { params: { format: 'pdf', days }, responseType: 'blob' }).then((res) => res.data),
  exportUserRiskCsv: (days = 90) =>
    dedupedGet<Blob>('/user/risk/export', { params: { format: 'csv', days }, responseType: 'blob' }).then((res) => res.data),
  exportUserRiskJson: (days = 90) =>
    requestData<UserRiskExportJson>(dedupedGet('/user/risk/export', { params: { format: 'json', days } })),

  // 管理员侧
  listReportTemplates: () =>
    requestData<{ templates: ReportTemplate[]; total: number }>(dedupedGet('/reports/templates')),
  generateUserRiskPdfSync: (payload: UserRiskReportRequest) =>
    request.post<Blob>('/reports/user-risk/pdf', payload, { responseType: 'blob', timeout: LONG_RUNNING_API_TIMEOUT_MS }).then((res) => res.data),
  generateUserRiskPdfAsync: (payload: UserRiskReportRequest) =>
    requestData<{ job_id: string; status: string; message: string }>(request.post('/reports/user-risk/pdf/async', payload, { timeout: LONG_RUNNING_API_TIMEOUT_MS })),
  getPdfJobStatus: (jobId: string) =>
    requestData<PdfJobStatus>(dedupedGet(`/reports/pdf/${jobId}/status`)),
  downloadPdf: (jobId: string) =>
    dedupedGet<Blob>(`/reports/pdf/${jobId}/download`, { responseType: 'blob' }).then((res) => res.data),
  listPdfJobs: () =>
    requestData<{ jobs: PdfJobItem[]; total: number }>(dedupedGet('/reports/pdf/jobs')),
  batchExportExcel: (payload: BatchExportRequest) =>
    request.post<Blob>('/reports/batch-export/excel', payload, { responseType: 'blob', timeout: LONG_RUNNING_API_TIMEOUT_MS }).then((res) => res.data),

  // PERF-P1-005：Excel 异步导出（创建 → 轮询状态 → 下载）
  createBatchExportExcelAsync: (payload: BatchExportRequest) =>
    requestData<ExcelJobCreateResult>(request.post('/reports/batch-export/excel/async', payload, { timeout: LONG_RUNNING_API_TIMEOUT_MS })),
  getExcelJobStatus: (jobId: string) =>
    requestData<ExcelJobStatus>(dedupedGet(`/reports/excel/${jobId}/status`)),
  downloadExcelJob: (jobId: string) =>
    dedupedGet<Blob>(`/reports/excel/${jobId}/download`, { responseType: 'blob' }).then((res) => res.data),
  listExcelJobs: () =>
    requestData<{ jobs: ExcelJobStatus[]; total: number }>(dedupedGet('/reports/excel/jobs')),

  // celery 变体（R-B：已并入统一端点 /reports/pdf/{job_id}/status|download，保留方法名兼容）
  // DEPRECATED: 请改用 getPdfJobStatus / downloadPdf
  generateUserRiskPdfCeleryAsync: (payload: UserRiskReportRequest) =>
    requestData<{ job_id: string; status: string; message: string; backend?: string }>(request.post('/reports/user-risk/pdf/celery-async', payload, { timeout: LONG_RUNNING_API_TIMEOUT_MS })),
  getCeleryPdfJobStatus: (jobId: string) =>
    requestData<PdfJobStatus>(dedupedGet(`/reports/pdf/${jobId}/status`)),
  downloadCeleryPdf: (jobId: string) =>
    dedupedGet<Blob>(`/reports/pdf/${jobId}/download`, { responseType: 'blob' }).then((res) => res.data),
}
