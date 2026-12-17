// frontend/src/api/contentGovernance.ts
// Phase 4 内容治理 API：字段与后端 app/schemas/governance.py 对齐。
import request, { dedupedGet, requestData } from './request'

/** 待审原因：未审核的新内容 / 超过复审周期的已发布内容 */
export type ContentReviewReason = 'pending_review' | 'overdue_for_review'

export interface PendingContentItem {
  id: number
  title: string | null
  content_type: string | null
  category: string | null
  status: string | null
  created_at: string | null
  needs_review_reason: ContentReviewReason | string | null
  days_since_creation: number | null
}

export interface PendingContentListResult {
  items: PendingContentItem[]
  total: number
  page: number
  page_size: number
  review_cycle_days: number
}

export interface PendingContentQuery {
  page?: number
  page_size?: number
}

export interface ReviewContentPayload {
  /** 后端要求必填，1~500 字 */
  reviewer_note: string
  /** 复审周期（天），后端默认 90，范围 7~365 */
  review_cycle_days?: number
}

export interface ContentReasonPayload {
  /** 后端要求必填，1~500 字 */
  reason: string
}

export interface GovernanceActionResult {
  content_id: number | null
  status: string | null
  reviewed_by: number | null
  reviewed_at: string | null
  review_cycle_days: number | null
  next_review_due: string | null
  takedown_by: number | null
  takedown_at: string | null
  restored_by: number | null
  restored_at: string | null
  reason: string | null
}

export interface ContentHistoryItem {
  id: number
  /** content.review / content.takedown / content.restore */
  action: string
  operator_id: number | null
  operator_role: string | null
  /** OperationLog.detail 为 JSON 字符串 */
  detail: string | null
  created_at: string | null
}

export interface ContentHistoryResult {
  content_id: number
  history: ContentHistoryItem[]
  total_events: number
}

export const contentGovernanceApi = {
  listPending: (params: PendingContentQuery = {}) =>
    requestData<PendingContentListResult>(
      dedupedGet('/content-governance/pending', { params })
    ),

  review: (contentId: number, payload: ReviewContentPayload) =>
    requestData<GovernanceActionResult>(
      request.post(`/content-governance/${contentId}/review`, payload)
    ),

  takedown: (contentId: number, payload: ContentReasonPayload) =>
    requestData<GovernanceActionResult>(
      request.post(`/content-governance/${contentId}/takedown`, payload)
    ),

  restore: (contentId: number, payload: ContentReasonPayload) =>
    requestData<GovernanceActionResult>(
      request.post(`/content-governance/${contentId}/restore`, payload)
    ),

  history: (contentId: number) =>
    requestData<ContentHistoryResult>(
      dedupedGet(`/content-governance/history/${contentId}`)
    ),
}
