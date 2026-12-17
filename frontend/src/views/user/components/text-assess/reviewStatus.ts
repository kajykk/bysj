/**
 * R01：文本自评 → 人工复核闭环的状态展示口径。
 *
 * 后端 `POST /user/data/text/analyze` 新增 review_required / review_status 等字段：
 * - created / merged：复核任务已登记，展示「已进入人工复核 + 求助提示」
 * - not_required：无需复核，不展示任何复核状态条
 * - failed：复核登记失败，必须明确失败与重试提示，**不得**伪装成「已进入复核」
 * - 缺失（旧后端）：review_required=true 时按「待复核」展示，避免危机文本无提示
 */
import type { TextReviewStatus } from '@/api/userRiskApi'

export interface ReviewStatusView {
  kind: 'pending' | 'failed'
  tone: 'warning' | 'error'
  titleKey: string
  messageKey: string
}

export function resolveReviewStatusView(
  status: TextReviewStatus | null | undefined,
  reviewRequired?: boolean | null
): ReviewStatusView | null {
  if (status === 'failed') {
    return {
      kind: 'failed',
      tone: 'error',
      titleKey: 'textAssess.reviewStatusFailedTitle',
      messageKey: 'textAssess.reviewStatusFailedMessage',
    }
  }
  if (status === 'created') {
    return {
      kind: 'pending',
      tone: 'warning',
      titleKey: 'textAssess.reviewStatusEnteredTitle',
      messageKey: 'textAssess.reviewStatusEnteredMessage',
    }
  }
  if (status === 'merged') {
    return {
      kind: 'pending',
      tone: 'warning',
      titleKey: 'textAssess.reviewStatusEnteredTitle',
      messageKey: 'textAssess.reviewStatusMergedMessage',
    }
  }
  if (status === 'not_required') return null
  // 旧后端未下发 review_status：仅在明确需要复核时给通用「待复核」提示
  if (reviewRequired === true) {
    return {
      kind: 'pending',
      tone: 'warning',
      titleKey: 'textAssess.reviewStatusEnteredTitle',
      messageKey: 'textAssess.reviewStatusEnteredMessage',
    }
  }
  return null
}
