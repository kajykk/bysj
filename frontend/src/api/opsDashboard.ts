// frontend/src/api/opsDashboard.ts
// Phase 4 运营看板 API：字段与后端 app/schemas/ops_dashboard.py 对齐。
// 所有端点均要求平台管理员权限，前端只读展示。
import { dedupedGet, requestData } from './request'
import type { KillSwitchState } from './killSwitchApi'

/** 复核任务统计（overview.review 与 review-metrics 共用同一结构） */
export interface ReviewStatusStats {
  status_distribution: Record<string, number>
  total_pending: number
  crisis_pending: number
  recent_7d_count: number
  avg_response_hours_7d: number | null
  sla_target_hours: number
  sla_met: boolean
}

export interface OpsCrisisStats {
  count_24h: number
  count_7d: number
  status_distribution_7d: Record<string, number>
}

export interface OpsFeedbackStats {
  count_7d: number
  /** 0~1；无反馈时为 null */
  agreement_rate_7d: number | null
}

export interface OpsContentStats {
  total: number
  status_distribution: Record<string, number>
  type_distribution: Record<string, number>
}

export interface OpsAuditEvent {
  id: number
  operator_id: number | null
  operator_role: string | null
  action_type: string
  target_type: string | null
  detail: string | null
  created_at: string | null
}

export interface OpsDashboardOverview {
  generated_at: string | null
  review: ReviewStatusStats | null
  crisis: OpsCrisisStats | null
  feedback: OpsFeedbackStats | null
  /** 复用 model-kill-switch 的状态类型，避免重复定义 */
  kill_switch: Partial<KillSwitchState> | null
  audit_events: OpsAuditEvent[] | null
  content: OpsContentStats | null
}

export interface ReviewMetricsResult extends Partial<ReviewStatusStats> {
  period_days: number
  since: string | null
}

export const opsDashboardApi = {
  overview: () =>
    requestData<OpsDashboardOverview>(dedupedGet('/ops-dashboard/overview')),

  /**
   * 复核详细指标。
   * 后端 recent_7d_count 实际按 since 起算：传 days=1 即得近 24h 复核量，
   * 传 days=7 即得近 7 天复核量。
   */
  reviewMetrics: (days = 7) =>
    requestData<ReviewMetricsResult>(
      dedupedGet('/ops-dashboard/review-metrics', { params: { days } })
    ),
}
