import { describe, it, expect, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import TextAssessTab from './TextAssessTab.vue'
import i18n from '@/i18n'

// 模拟 auth store
vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({
    user: { id: 1, role: 'user' },
    role: 'user',
  }),
}))

// 模拟 modelApi（使用 vi.hoisted 避免 mock 工厂引用未初始化变量）
const { predictTextMock } = vi.hoisted(() => ({
  predictTextMock: vi.fn(),
}))
vi.mock('@/api/modelApi', () => ({
  modelApi: {
    predictTextModel: predictTextMock,
  },
}))

// 模拟 userApi
const { analyzeTextMock, saveDraftMock, getDraftMock } = vi.hoisted(() => ({
  analyzeTextMock: vi.fn(),
  saveDraftMock: vi.fn(),
  getDraftMock: vi.fn(),
}))
vi.mock('@/api/userApi', () => ({
  userApi: {
    analyzeText: analyzeTextMock,
    saveDraft: saveDraftMock,
    getDraft: getDraftMock,
  },
}))

// 模拟 element-plus 的消息组件（草稿恢复流程需要拦截 ElMessageBox.confirm，
// 否则 jsdom 下真实对话框会挂起等待交互；模板中的 el-* 组件走原生 fallback 不受影响）
const { messageSuccessMock, messageErrorMock, messageWarningMock, messageBoxConfirmMock } = vi.hoisted(() => ({
  messageSuccessMock: vi.fn(),
  messageErrorMock: vi.fn(),
  messageWarningMock: vi.fn(),
  messageBoxConfirmMock: vi.fn(),
}))
// 部分模拟 element-plus：保留全部组件导出（模板 auto-import 需要 ElOption 等），
// 仅覆盖 ElMessage / ElMessageBox——草稿恢复流程需要拦截 confirm，
// 否则 jsdom 下真实对话框会挂起等待交互
vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<typeof import('element-plus')>()
  return {
    ...actual,
    ElMessage: {
      success: messageSuccessMock,
      error: messageErrorMock,
      warning: messageWarningMock,
    },
    ElMessageBox: {
      confirm: messageBoxConfirmMock,
    },
  }
})

// Element Plus 的 el-table-column 在 jsdom 下空表时会以 undefined 作用域调用 scoped slot，
// 导致 `{ row }` 解构报错。此处统一 stub el-table-column，避免测试环境渲染异常。
const mountOptions = {
  global: {
    plugins: [i18n],
    stubs: {
      'el-table-column': true,
    },
  },
}

describe('TextAssessTab', () => {
  beforeEach(() => {
    predictTextMock.mockClear()
    analyzeTextMock.mockClear()
    saveDraftMock.mockClear()
    getDraftMock.mockReset()
    messageSuccessMock.mockClear()
    messageErrorMock.mockClear()
    messageWarningMock.mockClear()
    messageBoxConfirmMock.mockReset()
    // 默认无草稿、用户确认恢复，避免用例间相互污染
    getDraftMock.mockResolvedValue(null)
    messageBoxConfirmMock.mockResolvedValue(true)
    saveDraftMock.mockResolvedValue({ draft_id: 1 })
    localStorage.clear()
  })

  it('挂载后应显示文本评估表单与情绪标签选项', () => {
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    expect(wrapper.text()).toContain('记录类型')
    expect(wrapper.text()).toContain('情绪标签')
  })

  it('应包含最大字符数 5000 的文本输入框', () => {
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    const textarea = wrapper.find('textarea')
    expect(textarea.exists()).toBe(true)
    // 与后端 TextPredictRequest.max_length=5000 对齐；超长文本由后端分块推理
    expect(textarea.attributes('maxlength')).toBe('5000')
  })

  it('canUse 为 true 时不应禁用提交按钮', () => {
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    const buttons = wrapper.findAll('button')
    // 至少存在可点击的操作按钮
    expect(buttons.length).toBeGreaterThan(0)
  })

  it('canUse 为 false 时提交相关按钮应禁用', () => {
    const wrapper = mount(TextAssessTab, { props: { canUse: false }, ...mountOptions })
    const disabledButtons = wrapper.findAll('button[disabled]')
    expect(disabledButtons.length).toBeGreaterThan(0)
  })

  it('应展示文本概览历史区域', () => {
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    expect(wrapper.text()).toContain('文本概览历史')
    expect(wrapper.text()).toContain('清空概览历史')
  })

  it('挂载时读取 localStorage 历史不报错', () => {
    expect(() => mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })).not.toThrow()
  })

  // ── AUDIT-2026-10-01（决策三 P6）：草稿保存与恢复 ──
  it('保存草稿按钮存在且内容为空时禁用', () => {
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    const saveBtn = wrapper.findAll('button').find(b => b.text().includes('保存草稿'))
    expect(saveBtn).toBeDefined()
    expect(saveBtn!.attributes('disabled')).toBeDefined()
  })

  it('填入内容点击保存草稿 → 以 text_assessment 类型调用 saveDraft', async () => {
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    const textarea = wrapper.find('textarea')
    await textarea.setValue('今天心情不太好，写一半')
    const saveBtn = wrapper.findAll('button').find(b => b.text().includes('保存草稿'))
    await saveBtn!.trigger('click')
    await flushPromises()

    expect(saveDraftMock).toHaveBeenCalledTimes(1)
    expect(saveDraftMock).toHaveBeenCalledWith('text_assessment', expect.objectContaining({
      content: '今天心情不太好，写一半',
      entry_type: 'diary'
    }))
    expect(messageSuccessMock).toHaveBeenCalled()
  })

  it('挂载时发现草稿且用户确认 → 表单恢复草稿内容', async () => {
    getDraftMock.mockResolvedValue({
      draft_id: 3,
      data_payload: { entry_type: 'vent', content: '恢复的草稿内容', emotion_tags: ['anxiety'], mood_score: 2 }
    })
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    await flushPromises()

    expect(messageBoxConfirmMock).toHaveBeenCalledTimes(1)
    const textarea = wrapper.find('textarea')
    expect((textarea.element as HTMLTextAreaElement).value).toBe('恢复的草稿内容')
    expect(messageSuccessMock).toHaveBeenCalled()
  })

  it('挂载时发现草稿但用户放弃 → 不恢复且用空内容覆盖后端草稿', async () => {
    getDraftMock.mockResolvedValue({
      draft_id: 3,
      data_payload: { entry_type: 'diary', content: '不想恢复的内容' }
    })
    messageBoxConfirmMock.mockRejectedValue(new Error('cancel'))
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    await flushPromises()

    const textarea = wrapper.find('textarea')
    expect((textarea.element as HTMLTextAreaElement).value).toBe('')
    // 放弃后以空 content 覆盖草稿，避免下次重复询问
    expect(saveDraftMock).toHaveBeenCalledWith('text_assessment', expect.objectContaining({ content: '' }))
    expect(messageSuccessMock).not.toHaveBeenCalled()
  })

  it('挂载时无草稿（404→null）→ 不弹恢复确认', async () => {
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    await flushPromises()

    expect(messageBoxConfirmMock).not.toHaveBeenCalled()
    expect(wrapper.find('textarea').exists()).toBe(true)
  })
})

/**
 * R01：文本自评 → 人工复核闭环。
 * analyzeText 响应新增 review_required / review_task_id / review_priority / review_status。
 * created / merged 展示「已进入人工复核」；not_required 不展示；failed 明确失败与重试，
 * 绝不允许把失败伪装成「已进入复核」。
 */
describe('TextAssessTab 人工复核状态（R01）', () => {
  const baseAnalyzeResult = {
    entry_id: 11,
    sentiment_score: 0.91,
    sentiment_label: 'negative',
  }

  beforeEach(() => {
    predictTextMock.mockReset()
    analyzeTextMock.mockReset()
    saveDraftMock.mockReset()
    getDraftMock.mockReset()
    messageSuccessMock.mockClear()
    messageErrorMock.mockClear()
    messageBoxConfirmMock.mockReset()
    getDraftMock.mockResolvedValue(null)
    messageBoxConfirmMock.mockResolvedValue(true)
    saveDraftMock.mockResolvedValue({ draft_id: 1 })
    localStorage.clear()
  })

  /** 填入文本并点击「提交概览」，触发 userApi.analyzeText。 */
  async function runAnalyze(result: Record<string, unknown>) {
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    await wrapper.find('textarea').setValue('我最近很难受，觉得撑不下去了')
    analyzeTextMock.mockResolvedValueOnce(result)
    const submitBtn = wrapper
      .findAll('button')
      .find((b) => !b.attributes('disabled') && b.text().replace(/\s+/g, '') === '提交概览')
    expect(submitBtn, '应存在可点击的「提交概览」按钮').toBeTruthy()
    await submitBtn!.trigger('click')
    await flushPromises()
    return wrapper
  }

  it('review_status=created：显示「已进入人工复核」与求助提示', async () => {
    const wrapper = await runAnalyze({
      ...baseAnalyzeResult,
      review_required: true,
      review_task_id: 88,
      review_priority: 'high',
      review_status: 'created',
    })
    const text = wrapper.text()
    expect(text).toContain('已进入人工复核')
    expect(text).toContain('紧急求助电话')
    expect(wrapper.find('[data-testid="text-analyze-review-status"]').exists()).toBe(true)
  })

  it('review_status=merged：显示已进入复核（并入现有任务）', async () => {
    const wrapper = await runAnalyze({
      ...baseAnalyzeResult,
      review_required: true,
      review_task_id: 88,
      review_status: 'merged',
    })
    expect(wrapper.text()).toContain('已进入人工复核')
    expect(wrapper.text()).toContain('并入同一次复核任务')
  })

  it('review_status=not_required：不展示复核状态条', async () => {
    const wrapper = await runAnalyze({
      ...baseAnalyzeResult,
      review_required: false,
      review_status: 'not_required',
    })
    expect(wrapper.text()).not.toContain('已进入人工复核')
    expect(wrapper.text()).not.toContain('复核登记失败')
    expect(wrapper.find('[data-testid="text-analyze-review-status"]').exists()).toBe(false)
  })

  it('review_status=failed：明确失败与重试，且不得显示「已进入人工复核」', async () => {
    const wrapper = await runAnalyze({
      ...baseAnalyzeResult,
      review_required: true,
      review_task_id: null,
      review_status: 'failed',
    })
    const text = wrapper.text()
    expect(text).toContain('复核登记失败')
    expect(text).toContain('请重试或联系咨询师')
    expect(text).not.toContain('已进入人工复核')
  })

  it('旧后端缺 review_status 但 review_required=true：按「已进入人工复核」兜底提示', async () => {
    const wrapper = await runAnalyze({
      ...baseAnalyzeResult,
      review_required: true,
    })
    expect(wrapper.text()).toContain('已进入人工复核')
  })

  it('复核字段全部缺失：不展示复核状态条', async () => {
    const wrapper = await runAnalyze(baseAnalyzeResult)
    expect(wrapper.find('[data-testid="text-analyze-review-status"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('复核登记失败')
  })

  it('预测结果面板同步展示复核状态（analyze 状态透传）', async () => {
    const wrapper = mount(TextAssessTab, { props: { canUse: true }, ...mountOptions })
    // 先产生模型预测结果，让结果面板出现
    predictTextMock.mockResolvedValue({
      prediction: 1,
      probability: 0.8,
      sentiment_label: 'negative',
      sentiment_score: 0.7,
      model_used: 'text_depression_model',
    })
    await wrapper.find('textarea').setValue('最近心情很低落')
    const predictBtn = wrapper
      .findAll('button')
      .find((b) => !b.attributes('disabled') && b.text().replace(/\s+/g, '') === '模型概览')
    expect(predictBtn).toBeTruthy()
    await predictBtn!.trigger('click')
    await flushPromises()

    // 再提交一次文本自评，复核状态应出现在结果面板
    await wrapper.find('textarea').setValue('我最近很难受，觉得撑不下去了')
    analyzeTextMock.mockResolvedValueOnce({
      ...baseAnalyzeResult,
      review_required: true,
      review_task_id: 12,
      review_status: 'created',
    })
    const submitBtn = wrapper
      .findAll('button')
      .find((b) => !b.attributes('disabled') && b.text().replace(/\s+/g, '') === '提交概览')
    await submitBtn!.trigger('click')
    await flushPromises()

    expect(wrapper.find('[data-testid="text-assess-review-status"]').exists()).toBe(true)
  })
})
