import request, { dedupedGet, requestData } from './request'
import type { AssessmentRecordItem } from './userTypes'

export interface ReportFactor {
  feature: string
  importance: number
  direction?: string
  type?: string
}

export interface RiskReport {
  risk_level: number
  risk_score: number
  severity: string
  trend: 'up' | 'down' | 'stable'
  main_factors: ReportFactor[]
  advice: string[]
  assessed_at: string | null
  physiological_score?: number | null
  modality_contributions?: {
    structured?: number | null
    text?: number | null
    physiological?: number | null
  }
  review_required?: boolean
  review_triggers?: string[]
  review_flags?: ReportFactor[]
  crisis_override?: boolean
  risk_factors?: ReportFactor[]
  protective_factors?: ReportFactor[]
}

export interface RiskTrendPoint {
  date: string
  risk_score: number
  risk_level: number
  assessment_type?: string | null
  structured_score?: number | null
  text_score?: number | null
  physiological_score?: number | null
  record_count?: number
}

export interface RiskTrend {
  days: number
  direction: 'up' | 'down' | 'stable'
  points: RiskTrendPoint[]
  physiological_scores?: { date: string; score: number }[]
}

export interface StructuredCollectResult {
  assessment_id: number
  risk_score: number
  risk_level: number
  severity: string
  risk_factors: { feature: string; importance: number; direction: string }[]
  // PERF-P1-004: 后端将预警生成 fire-and-forget 异步化，同步响应恒为 null。
  // 前端需三态渲染: true=已生成 / false=未生成 / null=处理中(异步待定)
  warning_generated: boolean | null
  warning_id: number | null
  // R03：用户侧评估响应也下发结构化阈值（与模型侧同源），作为前端阈值首选来源。
  // 缺失时前端依次回退 modelTabResult.thresholds → 本地常量并显式标注。
  thresholds?: { mild: number; moderate: number; high: number; critical: number } | null
  threshold_source?: 'calibration_v123_p25_p50_p75_p90' | 'fallback' | string | null
}

/** R01：文本自评进入人工复核闭环的登记状态。 */
export type TextReviewStatus = 'created' | 'merged' | 'not_required' | 'failed'

export interface TextAnalyzeResult {
  entry_id: number
  sentiment_score: number
  sentiment_label: string
  // R01：后端新增的复核登记结果（旧后端缺省时按无状态处理）
  review_required?: boolean
  review_task_id?: number | null
  review_priority?: string | null
  review_status?: TextReviewStatus | null
}

/**
 * 文本模型预测结果。
 *
 * SEC-FIX-2026-10-05: `sentiment_label` / `sentiment_score` 原声明为必填
 * （`string` / `number`），与后端契约不符 —— backend/app/schemas/model_predict.py:38-39
 * 两者都是 `Optional`：
 *
 *     sentiment_label: str | None = None
 *     sentiment_score: float | None = None
 *
 * 谎报非空的后果：TypeScript 静态检查完全放行，运行时后端返回 null 则
 * 模板里 `null.toFixed(2)` 抛 TypeError，Vue 渲染函数异常导致该组件子树
 * **白屏** —— 用户刚提交的分析文本与结果卡片一起消失，控制台只有一条报错。
 *
 * 修复顺序必须是「先改类型、再改模板」：只改模板不改类型，strict 永远
 * 抓不到下一处同类漏网。
 */
export interface TextPredictScoreComponents {
  score_kind: 'risk_score_not_confidence'
  ml_probability: number
  heuristic_score: number
  crisis_score: number
  model_weight: number
  heuristic_weight: number
  model_contribution: number
  heuristic_contribution: number
  disagreement: number
  matched_categories: string[]
  crisis_override: boolean
  decision_source: 'fusion' | 'crisis_rule'
}

export interface TextPredictChunkInfo {
  chunk_count: number
  chunk_size: number
  chunk_overlap: number
  /** 聚合口径：仅当文本被切块时返回，当前固定为 max（安全优先）。 */
  aggregation: 'max' | string
  chunk_probabilities: number[]
  chunk_offsets: [number, number][]
}

/** 人群/验证范围披露：只描述证据边界，不改变预测或风险等级。 */
export interface PopulationScope {
  scope_version: string
  population_id: string
  population_label: string
  language?: string | null
  setting?: string | null
  label_definition: string
  validation_cohort: string
  evidence_level: string
  transport_risk: string
  calibration_scope?: string | null
  intended_use: string
  out_of_scope: string[]
  automated_decision_allowed: boolean
  abstention_recommended: boolean
  abstention_reasons: string[]
  disclosure: string
}

export interface TextPredictModelResult {
  prediction: number
  probability: number
  /** 可空：模型回退路径可能不返回情绪标签。 */
  sentiment_label: string | null
  /** 可空：模型回退路径可能只返回 heuristic 分，不写回该字段。 */
  sentiment_score: number | null
  model_used: string
  distress_score?: number | null
  /** 统一风险分 0–100；旧后端可能缺省。 */
  risk_score?: number | null
  crisis_score?: number | null
  crisis_detected?: boolean
  crisis_keywords?: string[]
  matched_categories?: string[]
  suppressed_crisis_keywords?: string[]
  risk_level?: number | null
  crisis_override?: boolean
  /** 文本概率三态门控：normal / suspect / high_risk；旧后端可能为空。 */
  text_decision_state?: 'normal' | 'suspect' | 'high_risk' | null
  text_decision_thresholds?: { suspect_lower: number; high_upper: number } | null
  /** D4：第三人称/转述命中，仅记录不升级。 */
  third_person_matches?: Array<Record<string, unknown>>
  requires_human_review?: boolean
  review_reasons?: string[]
  risk_factors?: string[]
  protective_factors?: string[]
  risk_evidence?: Record<string, string[]>
  protective_evidence?: Record<string, string[]>
  /** 融合分量；`sentiment_score` 是风险分，不是置信度。 */
  score_components?: TextPredictScoreComponents | null
  /** 长文本分块信息；仅当输入被切块时返回。 */
  chunk_info?: TextPredictChunkInfo | null
  /** 人群与验证范围披露；旧缓存/旧后端可能为空。 */
  population_scope?: PopulationScope | null
}

/**
 * 草稿（GET /user/data/draft/{draft_type} 的 data 字段）。
 * data_payload 为保存时原样存取的任意 JSON 对象，结构由调用方约定。
 */
export interface UserDraft {
  draft_id: number
  data_payload: Record<string, unknown>
}

export interface ActiveIntervention {
  plan: {
    id: number | null
    plan_name: string
    risk_level: number
    start_date: string | null
    progress: number
    dominant_modality?: string | null
  }
  tasks: {
    id: number
    task_name: string
    task_type: string
    description: string
    schedule: string
    duration_minutes: number
    today_status: 'pending' | 'completed' | 'missed' | 'skipped' | 'postponed'
    feedback_score: number | null
    feedback_note: string | null
    modality_based_actions?: string[]
  }[]
}

export interface InterventionHistoryItem {
  plan_id: number
  plan_name: string
  status: string
  start_date: string
  end_date: string | null
  completion_rate: number
  risk_change: unknown
  dominant_modality?: string | null
}

export const userRiskApi = {
  getRiskReport: () => requestData<RiskReport>(dedupedGet('/user/risk/report')),
  getRiskTrend: (days = 30) => requestData<RiskTrend>(dedupedGet('/user/risk/trend', { params: { days } })),
  collectStructuredData: (payload: { assessment_type: string; data_payload: Record<string, number | string> }) =>
    requestData<StructuredCollectResult>(request.post('/user/data/collect', payload)),
  analyzeText: (payload: { entry_type: string; content: string; emotion_tags?: string[]; mood_score?: number }) =>
    requestData<TextAnalyzeResult>(request.post('/user/data/text/analyze', payload)),
  recordPhysiological: (payload: Record<string, unknown>) => requestData<{ record_id: number }>(request.post('/user/data/physiological/record', payload)),
  predictTextModel: (text: string) => requestData<TextPredictModelResult>(request.post('/model/predict/text', { text })),
  /**
   * ⚠️ 不要用它渲染「评估历史详情」（FIX-2026-10-08）。
   *
   * 后端 `GET /user/risk/assessments/{id}` 查的是 `risk_assessments`
   * （backend/app/api/v1/user_risk.py:112-139），而「评估历史」列表行
   * `GET /user/data/history` 的 id 来自 structured_assessments / text_entries /
   * physiological_records —— **两个独立 ID 空间**。用列表 id 调这里必然 404，
   * 撞上同号更是显示另一条记录的数据。
   *
   * 评估历史详情已改为前端本地渲染列表已下发的 `data` 载荷
   * （见 views/user/UserAssessmentDetailPage.vue），本方法目前无生产调用方，
   * 仅保留 API 层映射；若后端后续新增与列表同源的详情端点，请在那里对接。
   */
  getAssessmentDetail: (id: number) => requestData<AssessmentRecordItem>(dedupedGet(`/user/risk/assessments/${id}`)),

  /**
   * AUDIT-2026-10-01（决策三 P6）：保存填报草稿（POST /user/data/draft，upsert 语义）。
   * 后端对同一 (user_id, draft_type) 覆盖写，返回 { draft_id }。
   * draft_type 为 1-50 字符自由串（DraftUpsertRequest 约束），业务语义由调用方约定。
   */
  saveDraft: (draftType: string, dataPayload: Record<string, unknown>) =>
    requestData<{ draft_id: number }>(request.post('/user/data/draft', { draft_type: draftType, data_payload: dataPayload })),

  /**
   * 读取草稿（GET /user/data/draft/{draft_type}）。
   * 后端无草稿时返回 404——此处转换为 null，调用方无需为「没有草稿」这一正常情况写 try/catch。
   * 其他错误（网络/5xx/未登录）照常抛出。
   */
  getDraft: async (draftType: string): Promise<UserDraft | null> => {
    try {
      return await requestData<UserDraft>(dedupedGet(`/user/data/draft/${encodeURIComponent(draftType)}`))
    } catch (error) {
      const status = (error as { response?: { status?: number } } | null)?.response?.status
      if (status === 404) return null
      throw error
    }
  },
}
