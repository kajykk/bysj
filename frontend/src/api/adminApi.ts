import request, { dedupedGet, requestData, requestPageData } from './request'
import { buildPageParams } from './business.shared'
import type { PageQuery } from '@/types/api'
import type { AuditLogsResult, ConfigItem, CrisisEventItem, ModelFeedbackItem, OperationLogItem, TemplateItem, ThresholdItem } from './adminTypes'
import type { TaskType } from './taskTypes'

export type { AuditCompliance, AuditLogsResult, ConfigItem, CrisisEventItem, ModelFeedbackItem, OperationLogItem, TemplateItem, ThresholdItem } from './adminTypes'

// ===== 统计（P1-15 / F-03：SQL 层聚合，替代 page_size:200 全量拉取）=====

/** 危机事件状态分布统计（GET /reviews/crisis-events/stats），口径同 getCrisisEvents 不带过滤。 */
export interface CrisisEventStats {
  total: number
  detected: number
  reviewed: number
  escalated: number
  resolved: number
}

/** 操作日志角色分布统计（GET /admin/operation-logs/stats），口径同 listAdminOperationLogs 不带过滤。 */
export interface OperationLogStats {
  total: number
  user: number
  counselor: number
  admin: number
  super_admin: number
}

export const adminApi = {
  listAdminTemplates: (query?: PageQuery) => requestPageData<TemplateItem>(dedupedGet('/admin/templates', { params: buildPageParams(query) })),

  upsertAdminTemplate: (payload: {
    id?: number
    template_name: string
    applicable_levels: number[]
    task_list: Array<{
      task_name: string
      task_type: TaskType
      description?: string | null
      schedule?: 'daily' | 'weekly' | 'monthly' | 'once' | 'manual' | null
      duration_minutes?: number | null
      sort_order?: number | null
    }>
    estimated_weeks?: number | null
    status?: 'active' | 'inactive'
  }) =>
    requestData<{ template_id: number }>(request.post('/admin/templates', payload)),

  // ISS-075: 删除干预模板
  deleteAdminTemplate: (templateId: number) =>
    requestData<{ message: string }>(request.delete(`/admin/templates/${templateId}`)),

  listAdminThresholds: () => requestData<{ items: ThresholdItem[] }>(dedupedGet('/admin/thresholds')),

  upsertAdminThreshold: (payload: Omit<ThresholdItem, 'id'>) => requestData<{ threshold_id: number }>(request.post('/admin/thresholds', payload)),

  listAdminConfigs: () => requestData<{ items: ConfigItem[] }>(dedupedGet('/admin/configs')),

  upsertAdminConfig: (payload: { config_key: string; config_value: Record<string, unknown>; description?: string }) =>
    requestData<{ config_id: number }>(request.post('/admin/configs', payload)),

  listAdminFeedbacks: (query?: PageQuery) => requestPageData<ModelFeedbackItem>(dedupedGet('/admin/model-feedbacks', { params: buildPageParams(query) })),

  // SEC-FIX (M4): 补充 operator_name 筛选 (后端 /admin/operation-logs 已支持)
  listAdminOperationLogs: (query?: PageQuery & { action_type?: string; operator_role?: string; operator_name?: string; start_time?: string; end_time?: string }) =>
    requestPageData<OperationLogItem>(dedupedGet('/admin/operation-logs', {
      params: { ...buildPageParams(query), action_type: query?.action_type, operator_role: query?.operator_role, operator_name: query?.operator_name, start_time: query?.start_time, end_time: query?.end_time }
    })),

  // P1-15 / F-03: 操作日志角色分布统计（SQL 层聚合）。原实现 page_size:200
  // 拉全量到前端 filter，日志超 200 条时分子截断、分母不截断，分布是错的；
  // 且 detail 含 IP/request_id，传输 200 条完整记录的泄露面也随放大。
  getOperationLogStats: () =>
    requestData<OperationLogStats>(dedupedGet('/admin/operation-logs/stats')),

  // M-03 / ROUND_35: 后端改为逐行 StreamingResponse CSV（与
  // /admin/crisis-events/export 同口径：90 天跨度 + 记录数上限），前端统一
  // 按 Blob 接收下载，不再解析 {items,total}。单元格公式注入防护在后端。
  exportAdminOperationLogs: (query?: { action_type?: string; operator_role?: string; operator_name?: string; start_time?: string; end_time?: string }): Promise<Blob> =>
    dedupedGet('/admin/operation-logs/export', {
      params: { action_type: query?.action_type, operator_role: query?.operator_role, operator_name: query?.operator_name, start_time: query?.start_time, end_time: query?.end_time },
      responseType: 'blob'
    }).then((res) => res.data as Blob),

  // AUDIT-2026-10-01（决策三 P2）：合规审计日志查询（GDPR/等保 2.0 场景）。
  // 响应多出 compliance 统计块，故不走 requestPageData，取完整 AuditLogsResult。
  // action_types 为数组参数：axios 默认序列化成 key[]=v（FastAPI 不解析），
  // 显式 indexes: null 使其输出 key=v1&key=v2，与 FastAPI Query(list) 对齐。
  listAuditLogs: (query?: PageQuery & { action_types?: string[]; operator_role?: string; target_type?: string; start_time?: string; end_time?: string }) =>
    requestData<AuditLogsResult>(dedupedGet('/admin/audit-logs', {
      params: { ...buildPageParams(query), action_types: query?.action_types, operator_role: query?.operator_role, target_type: query?.target_type, start_time: query?.start_time, end_time: query?.end_time },
      paramsSerializer: { indexes: null }
    })),

  getAdminStats: () => requestData<{
    total_users: number
    total_counselors: number
    today_warnings: number
    today_unhandled_warnings: number
    total_assessments: number
    high_risk_users: number
    total_templates: number
    active_templates: number
    // H-9 修复：补充 yesterday_* 字段，供 AdminDashboard 计算环比趋势
    yesterday_users: number
    yesterday_warnings: number
    yesterday_assessments: number
    yesterday_templates: number
  }>(dedupedGet('/admin/stats')),

  // H-AUDIT-01: /health 是根路径探针 (nginx 已代理 /health -> backend /health),
  // 且返回裸 JSON 而非 {code,data} 信封, 不能走 /api/v1 前缀或 requestData 解包
  getHealthStatus: async (): Promise<{ status: string; checks: Record<string, string> }> => {
    const res = await dedupedGet<{ status: string; checks: Record<string, string> }>('/health', { baseURL: '' })
    return res.data
  },

  getCrisisEvents: (query?: PageQuery & { status?: string; start_date?: string; end_date?: string }) =>
    requestPageData<CrisisEventItem>(dedupedGet('/reviews/crisis-events', {
      params: {
        ...buildPageParams(query),
        status: query?.status,
        start_date: query?.start_date,
        end_date: query?.end_date
      }
    })),

  // P1-15 / F-03: 危机事件状态分布统计（SQL 层聚合，租户隔离口径同列表）。
  // 原实现 page_size:200 拉全量到前端 filter，事件超 200 条时分子截断、
  // 分母不截断，分布是错的；且事件含 input_summary/crisis_keywords，
  // 传输 200 条完整记录的泄露面也随放大。
  getCrisisEventStats: () =>
    requestData<CrisisEventStats>(dedupedGet('/reviews/crisis-events/stats')),

  exportCrisisEvents: (startDate: string, endDate: string): Promise<Blob> =>
    dedupedGet('/admin/crisis-events/export', {
      params: { start_date: startDate, end_date: endDate },
      responseType: 'blob'
    })
      .then((res) => res.data as Blob),

  // ISS-072 修复：危机事件状态流转（处理 / 升级 / 关闭）
  handleCrisisEvent: (eventId: number, payload: { action: string; note?: string | null }) =>
    requestData<CrisisEventItem>(request.post(`/reviews/crisis-events/${eventId}/handle`, payload)),

  escalateCrisisEvent: (eventId: number, payload: { reason: string }) =>
    requestData<CrisisEventItem>(request.post(`/reviews/crisis-events/${eventId}/escalate`, payload)),

  closeCrisisEvent: (eventId: number, payload: { note?: string | null }) =>
    requestData<CrisisEventItem>(request.post(`/reviews/crisis-events/${eventId}/close`, payload)),

  // ISS-074 修复：管理员 GDPR 端点（导出 / 匿名化任意用户）
  exportUserGdpr: (userId: number): Promise<Blob> =>
    dedupedGet<Blob>(      `/admin/gdpr/export/${userId}`, { responseType: 'blob' })
      .then((res) => res.data as Blob),

  deleteUserGdpr: (userId: number, payload: { confirm: boolean; reason: string }) =>
    requestData<Record<string, unknown>>(
      request.post(`/admin/gdpr/delete/${userId}`, payload)
    ),
}
