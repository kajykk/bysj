import request, { dedupedGet, requestData } from './request'
import { reportsApi } from './reportsApi'

export const userFileApi = {
  // L-14：同一导出端点收敛到 reportsApi 一处实现，统一返回 Blob，避免两套封装返回类型不一致。
  exportRiskPdf: (days = 90) => reportsApi.exportUserRiskPdf(days),

  exportRiskData: (format: 'json' | 'csv' | 'pdf', days = 90) => dedupedGet<Blob>('/user/risk/export', { params: { format, days }, responseType: 'blob' }),

  uploadFile: (formData: FormData, category?: string) => {
    const params = category ? { category } : {}
    // C-FE-1 修复：删除手动设置的 'Content-Type': 'multipart/form-data'，
    // 让浏览器自动生成带 boundary 的 Content-Type，否则后端无法解析请求体
    // S5b：响应 url 为短时签名媒体 URL（含 expires/signature），请在有效期内使用，勿长期持久化。
    return requestData<{ url: string; filename: string; original_name: string; size: number; content_type: string }>(
      request.post('/user/upload', formData, { params })
    )
  },

  /**
   * AUDIT-2026-10-01（决策三 P6）：批量上传（POST /user/upload/batch）。
   *
   * 后端单次上限 10 个文件（超出返回 400），单文件失败只影响该项结果（带 error 字段），
   * 因此调用方应逐项检查 items，而不是只看 failed 计数。
   */
  uploadFiles: (formData: FormData, category?: string) => {
    const params = category ? { category } : {}
    return requestData<UploadBatchResult>(request.post('/user/upload/batch', formData, { params }))
  },
}

export interface UploadBatchItem {
  /** S5b：短时签名媒体 URL（含 expires/signature），过期后需重新获取。 */
  url?: string
  filename?: string
  original_name?: string
  size?: number
  content_type?: string
  /** 单文件失败时由后端填充；成功项不含此字段 */
  error?: string
  [key: string]: unknown
}

export interface UploadBatchResult {
  items: UploadBatchItem[] | null
  count: number | null
  total: number | null
  failed: number | null
}
