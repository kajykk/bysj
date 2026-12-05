import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import UserRiskPage from './UserRiskPage.vue'
import i18n from '@/i18n'

const { getRiskReportMock, getRiskTrendMock, predictFusionModelMock } = vi.hoisted(() => ({
  getRiskReportMock: vi.fn(),
  getRiskTrendMock: vi.fn(),
  predictFusionModelMock: vi.fn(),
}))

vi.mock('@/api/modelApi', () => ({
  modelApi: {
    getRiskReport: getRiskReportMock,
    getRiskTrend: getRiskTrendMock,
    predictFusionModel: predictFusionModelMock,
  },
}))

vi.mock('@/api/userApi', () => ({
  userApi: {
    exportRiskData: vi.fn(),
  },
}))

vi.mock('@/stores/auth', () => ({
  useAuthStore: () => ({ role: 'user' }),
}))

vi.mock('@/composables/useAnalytics', () => ({
  useAnalytics: () => ({ track: vi.fn() }),
}))

const FusionTabStub = defineComponent({
  name: 'FusionAssessTab',
  emits: ['submit'],
  setup(_, { emit }) {
    return () => h('button', {
      'data-testid': 'fusion-submit',
      onClick: () => emit('submit', false),
    }, 'fusion submit')
  },
})

const DialogStub = defineComponent({
  name: 'ElDialog',
  props: {
    modelValue: { type: Boolean, default: false },
    title: { type: String, default: '' },
  },
  setup(props, { slots }) {
    return () => props.modelValue
      ? h('section', { 'data-testid': 'crisis-dialog' }, [
          h('h2', props.title),
          slots.default?.(),
          slots.footer?.(),
        ])
      : null
  },
})

const SlotStub = defineComponent({
  name: 'SlotStub',
  setup(_, { slots }) {
    return () => h('div', slots.default?.())
  },
})

describe('UserRiskPage 危机求助指引', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    getRiskReportMock.mockReset()
    getRiskTrendMock.mockReset()
    predictFusionModelMock.mockReset()
    getRiskReportMock.mockResolvedValue(null)
    getRiskTrendMock.mockResolvedValue({ days: 30, direction: 'stable', points: [] })
    predictFusionModelMock.mockResolvedValue({ crisis_override: true })
  })

  it('crisis_override 仍打开弹窗，并只展示通用紧急求助资源', async () => {
    const wrapper = mount(UserRiskPage, {
      global: {
        plugins: [i18n],
        stubs: {
          ElDialog: DialogStub,
          ElTabs: SlotStub,
          ElTabPane: SlotStub,
          RiskReportTab: true,
          StructuredAssessTab: true,
          TextAssessTab: true,
          ExperimentTab: true,
          PhysioTab: true,
          FusionAssessTab: FusionTabStub,
          AppIcon: true,
        },
      },
    })
    await flushPromises()

    expect(wrapper.find('[data-testid="crisis-dialog"]').exists()).toBe(false)
    await wrapper.get('[data-testid="fusion-submit"]').trigger('click')
    await flushPromises()

    const dialog = wrapper.get('[data-testid="crisis-dialog"]')
    expect(dialog.text()).toContain('危机预警')
    expect(dialog.text()).toContain('120 / 110')
    expect(dialog.text()).toContain('学校心理中心')
    expect(dialog.text()).toContain('可信亲友')
    expect(dialog.text()).toContain('专业心理机构')
    expect(dialog.text()).not.toContain('400-161-9995')
    expect(dialog.text()).not.toContain('010-82951332')
    expect(dialog.text()).not.toContain('400-821-1215')
    expect(dialog.text()).not.toContain('李医生')
  })
})
