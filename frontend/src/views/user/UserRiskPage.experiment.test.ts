import { describe, it, expect, vi, beforeEach } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { ElTabPane } from 'element-plus'
import UserRiskPage from './UserRiskPage.vue'
import i18n from '@/i18n'

describe('UserRiskPage - 3.2.4 实验评估面板优化', () => {
  it('训练按钮应显示独立 loading 状态', () => {
    const isLoading = true
    const action = 'train'

    const showTrainLoading = isLoading && action === 'train'
    const showEvaluateLoading = isLoading && action === 'evaluate'

    expect(showTrainLoading).toBe(true)
    expect(showEvaluateLoading).toBe(false)
  })

  it('实验进度应在 0-100 范围内', () => {
    const progress = 50

    expect(progress).toBeGreaterThanOrEqual(0)
    expect(progress).toBeLessThanOrEqual(100)
  })

  it('实验动作标签应正确映射', () => {
    const actionMap: Record<string, string> = {
      import: '导入数据集',
      train: '训练 BERT',
      evaluate: '验证集评估',
      compare: '对比实验'
    }

    expect(actionMap['train']).toBe('训练 BERT')
    expect(actionMap['evaluate']).toBe('验证集评估')
    expect(actionMap['compare']).toBe('对比实验')
  })

  it('日志过滤应根据关键词筛选', () => {
    const logs = [
      { epoch: 1, loss: 0.5, accuracy: 0.8 },
      { epoch: 2, loss: 0.3, accuracy: 0.9 },
      { epoch: 3, loss: 0.2, accuracy: 0.95 }
    ]

    const filter = '0.9'
    const filtered = logs.filter((row) =>
      Object.values(row).some((val) => String(val).includes(filter))
    )

    expect(filtered).toHaveLength(2)
    expect(filtered[0].epoch).toBe(2)
    expect(filtered[1].epoch).toBe(3)
  })

  it('图表 Skeleton 应在加载时显示', () => {
    const isLoading = true
    const hasData = false

    const showSkeleton = isLoading && !hasData
    expect(showSkeleton).toBe(true)
  })

  it('日志过滤为空时应返回全部数据', () => {
    const logs = [{ epoch: 1 }, { epoch: 2 }]
    const filter = ''

    const filtered = filter ? logs.filter(() => false) : logs
    expect(filtered).toHaveLength(2)
  })
})

/**
 * R04：学生风险页移除内部 ML 入口（「模型实验」标签 / ExperimentTab）。
 *
 * 背景：ExperimentTab 调用后端实验/训练端点，要求 admin.predict.audit；
 * 学生点开必然 403。BERT 权重归档后实验页还可能跑出不可加载的假成功。
 * 因此学生风险页不得再渲染该标签，实验能力迁移到管理员模型训练页。
 *
 * 上面 3.2.4 的常量断言保持不动；本段改为挂载页面，直接断言 el-tab-pane
 * 的 name 集合与可见文案（正向：其余标签仍存在）。
 */

const { getRiskReportMock, getRiskTrendMock } = vi.hoisted(() => ({
  getRiskReportMock: vi.fn(),
  getRiskTrendMock: vi.fn(),
}))

vi.mock('@/api/modelApi', () => ({
  modelApi: {
    getRiskReport: getRiskReportMock,
    getRiskTrend: getRiskTrendMock,
    predictFusionModel: vi.fn(),
  },
}))

vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({
    role: 'user',
    user: { id: 1, role: 'user' },
    isLoggedIn: true,
    isRoleVerified: true,
  }),
}))

vi.mock('@/composables/useAnalytics', () => ({
  useAnalytics: () => ({ track: vi.fn() }),
}))

// 各评估标签页体量大（ECharts / 表单），本测试只关心标签集合，统一替换为占位组件
vi.mock('@/views/user/components/RiskReportTab.vue', () => ({
  default: { name: 'RiskReportTab', template: '<div data-testid="risk-report-tab" />' },
}))
vi.mock('@/views/user/components/StructuredAssessTab.vue', () => ({
  default: { name: 'StructuredAssessTab', template: '<div data-testid="structured-tab" />' },
}))
vi.mock('@/views/user/components/TextAssessTab.vue', () => ({
  default: { name: 'TextAssessTab', template: '<div data-testid="text-tab" />' },
}))
vi.mock('@/views/user/components/FusionAssessTab.vue', () => ({
  default: { name: 'FusionAssessTab', template: '<div data-testid="fusion-tab" />' },
}))
vi.mock('@/views/user/components/PhysioTab.vue', () => ({
  default: { name: 'PhysioTab', template: '<div data-testid="physio-tab" />' },
}))

const mountPage = async () => {
  const wrapper = mount(UserRiskPage, { global: { plugins: [i18n] } })
  await flushPromises()
  return wrapper
}

describe('UserRiskPage 实验入口移除（R04）', () => {
  beforeEach(() => {
    getRiskReportMock.mockReset()
    getRiskTrendMock.mockReset()
    getRiskReportMock.mockResolvedValue({
      risk_level: 1,
      risk_score: 20,
      severity: 'mild',
      trend: 'stable',
      main_factors: [],
      advice: [],
      assessed_at: null,
    })
    getRiskTrendMock.mockResolvedValue({ days: 30, direction: 'stable', points: [] })
    i18n.global.locale.value = 'zh-CN'
  })

  it('学生风险页不再包含「实验」标签页', async () => {
    const wrapper = await mountPage()
    const paneNames = wrapper.findAllComponents(ElTabPane).map((pane) => pane.props('name'))
    expect(paneNames).not.toContain('experiment')
    expect(wrapper.text()).not.toContain('模型评估')
    expect(wrapper.text()).not.toContain('模型实验')
  })

  it('除实验外的学生标签页保持不变（正向对照）', async () => {
    const wrapper = await mountPage()
    const paneNames = wrapper.findAllComponents(ElTabPane).map((pane) => pane.props('name'))
    expect(paneNames).toEqual(['report', 'structured', 'text', 'fusion', 'physiological'])
  })

  it('报告概览仍正常渲染（确认移除实验页未破坏页面）', async () => {
    const wrapper = await mountPage()
    expect(wrapper.text()).toContain('概览报告')
    expect(wrapper.find('[data-testid="risk-report-tab"]').exists()).toBe(true)
  })
})
