// frontend/src/api/reportsApi.test.ts
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('./request', () => ({
  default: {
    get: vi.fn((url: string, config?: unknown) => Promise.resolve({ url, config })),
    post: vi.fn((url: string, data?: unknown, config?: unknown) => Promise.resolve({ url, data, config })),
  },
  dedupedGet: vi.fn((url: string, config?: unknown) => Promise.resolve({ url, config })),
  requestData: vi.fn(async (promise: Promise<{ data: unknown }>) => {
    const response = await promise
    return response.data
  }),
  LONG_RUNNING_API_TIMEOUT_MS: 420000,
}))

import request, { dedupedGet, requestData } from './request'
import { reportsApi } from './reportsApi'

describe('api/reportsApi', () => {
  beforeEach(() => vi.clearAllMocks())

  describe('用户侧导出', () => {
    it('exportUserRiskPdf 调 GET /user/risk/export?format=pdf 且 responseType=blob', async () => {
      (dedupedGet as any).mockResolvedValueOnce({ data: new Blob() })
      await reportsApi.exportUserRiskPdf(90)
      expect(dedupedGet).toHaveBeenCalledWith('/user/risk/export', { params: { format: 'pdf', days: 90 }, responseType: 'blob' })
    })
    it('exportUserRiskCsv 默认 days=90', async () => {
      (dedupedGet as any).mockResolvedValueOnce({ data: new Blob() })
      await reportsApi.exportUserRiskCsv()
      expect(dedupedGet).toHaveBeenCalledWith('/user/risk/export', { params: { format: 'csv', days: 90 }, responseType: 'blob' })
    })
    it('exportUserRiskJson 走 requestData 非 blob', async () => {
      (requestData as any).mockResolvedValueOnce({ points: [] })
      await reportsApi.exportUserRiskJson(30)
      expect(dedupedGet).toHaveBeenCalledWith('/user/risk/export', { params: { format: 'json', days: 30 } })
    })
  })

  describe('管理员侧', () => {
    it('listReportTemplates 调 GET /reports/templates', async () => {
      (requestData as any).mockResolvedValueOnce({ templates: [], total: 0 })
      await reportsApi.listReportTemplates()
      expect(dedupedGet).toHaveBeenCalledWith('/reports/templates')
    })
    it('generateUserRiskPdfSync POST /reports/user-risk/pdf 且 responseType=blob', async () => {
      (request.post as any).mockResolvedValueOnce({ data: new Blob() })
      await reportsApi.generateUserRiskPdfSync({ user_id: 1, user_name: 'x', risk_level: '2', risk_trend: [], recommendations: [] })
      expect(request.post).toHaveBeenCalledWith('/reports/user-risk/pdf', { user_id: 1, user_name: 'x', risk_level: '2', risk_trend: [], recommendations: [] }, { responseType: 'blob', timeout: 420000 })
    })
    it('generateUserRiskPdfAsync POST 返回 job_id', async () => {
      (requestData as any).mockResolvedValueOnce({ job_id: 'j1', status: 'queued', message: 'ok' })
      const res = await reportsApi.generateUserRiskPdfAsync({ user_id: 1, user_name: 'x', risk_level: '1', risk_trend: [], recommendations: [] })
      expect(res.job_id).toBe('j1')
    })
    it('getPdfJobStatus GET /reports/pdf/{id}/status', async () => {
      (requestData as any).mockResolvedValueOnce({ job_id: 'j1', status: 'completed', progress: 100 })
      await reportsApi.getPdfJobStatus('j1')
      expect(dedupedGet).toHaveBeenCalledWith('/reports/pdf/j1/status')
    })
    it('downloadPdf GET /reports/pdf/{id}/download responseType=blob', async () => {
      (dedupedGet as any).mockResolvedValueOnce({ data: new Blob() })
      await reportsApi.downloadPdf('j1')
      expect(dedupedGet).toHaveBeenCalledWith('/reports/pdf/j1/download', { responseType: 'blob' })
    })
    it('listPdfJobs GET /reports/pdf/jobs', async () => {
      (requestData as any).mockResolvedValueOnce({ jobs: [], total: 0 })
      await reportsApi.listPdfJobs()
      expect(dedupedGet).toHaveBeenCalledWith('/reports/pdf/jobs')
    })
    it('batchExportExcel POST /reports/batch-export/excel responseType=blob', async () => {
      (request.post as any).mockResolvedValueOnce({ data: new Blob() })
      await reportsApi.batchExportExcel({ data: [{ data: { a: 1 } }], columns: ['a'], filename: 'r.xlsx' })
      expect(request.post).toHaveBeenCalledWith('/reports/batch-export/excel', { data: [{ data: { a: 1 } }], columns: ['a'], filename: 'r.xlsx' }, { responseType: 'blob', timeout: 420000 })
    })
  })

  describe('Excel 异步导出（PERF-P1-005）', () => {
    it('createBatchExportExcelAsync POST /reports/batch-export/excel/async', async () => {
      (requestData as any).mockResolvedValueOnce({ job_id: 'e1', status: 'queued' })
      const res = await reportsApi.createBatchExportExcelAsync({ data: [{ data: { a: 1 } }], filename: 'r.xlsx' })
      expect(request.post).toHaveBeenCalledWith(
        '/reports/batch-export/excel/async',
        { data: [{ data: { a: 1 } }], filename: 'r.xlsx' },
        { timeout: 420000 }
      )
      expect(res.job_id).toBe('e1')
    })

    it('getExcelJobStatus GET /reports/excel/{id}/status', async () => {
      (requestData as any).mockResolvedValueOnce({ id: 'e1', status: 'running', progress: 50 })
      const res = await reportsApi.getExcelJobStatus('e1')
      expect(dedupedGet).toHaveBeenCalledWith('/reports/excel/e1/status')
      expect(res.progress).toBe(50)
    })

    it('downloadExcelJob GET /reports/excel/{id}/download responseType=blob', async () => {
      (dedupedGet as any).mockResolvedValueOnce({ data: new Blob() })
      await reportsApi.downloadExcelJob('e1')
      expect(dedupedGet).toHaveBeenCalledWith('/reports/excel/e1/download', { responseType: 'blob' })
    })

    it('listExcelJobs GET /reports/excel/jobs', async () => {
      (requestData as any).mockResolvedValueOnce({ jobs: [], total: 0 })
      await reportsApi.listExcelJobs()
      expect(dedupedGet).toHaveBeenCalledWith('/reports/excel/jobs')
    })
  })

  describe('celery 变体（仅接通）', () => {
    it('generateUserRiskPdfCeleryAsync POST celery-async', async () => {
      (requestData as any).mockResolvedValueOnce({ job_id: 'c1', status: 'queued', message: 'ok' })
      await reportsApi.generateUserRiskPdfCeleryAsync({ user_id: 1, user_name: 'x', risk_level: '1', risk_trend: [], recommendations: [] })
      expect(request.post).toHaveBeenCalledWith('/reports/user-risk/pdf/celery-async', expect.any(Object), { timeout: 420000 })
    })
    it('getCeleryPdfJobStatus GET 统一 status 端点 (R-B)', async () => {
      (requestData as any).mockResolvedValueOnce({ status: 'running' })
      await reportsApi.getCeleryPdfJobStatus('c1')
      expect(dedupedGet).toHaveBeenCalledWith('/reports/pdf/c1/status')
    })
    it('downloadCeleryPdf GET 统一 download 端点 (R-B)', async () => {
      (dedupedGet as any).mockResolvedValueOnce({ data: new Blob() })
      await reportsApi.downloadCeleryPdf('c1')
      expect(dedupedGet).toHaveBeenCalledWith('/reports/pdf/c1/download', { responseType: 'blob' })
    })
  })
})
