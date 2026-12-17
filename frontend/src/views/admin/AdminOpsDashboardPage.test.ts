import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import AdminOpsDashboardPage from './AdminOpsDashboardPage.vue'
import i18n from '@/i18n'

const { overviewMock, reviewMetricsMock, adminStatsMock } = vi.hoisted(() => ({
  overviewMock: vi.fn(),
  reviewMetricsMock: vi.fn(),
  adminStatsMock: vi.fn(),
}))

vi.mock('@/api/opsDashboard', () => ({
  opsDashboardApi: {
    overview: overviewMock,
    reviewMetrics: reviewMetricsMock,
  },
}))
vi.mock('@/api/adminApi', () => ({
  adminApi: { getAdminStats: adminStatsMock },
}))

function mockSuccess() {
  overviewMock.mockResolvedValue({
    generated_at: '2026-12-18T02:00:00',
    review: null,
    crisis: { count_24h: 3, count_7d: 8, status_distribution_7d: { detected: 5, resolved: 3 } },
    feedback: { count_7d: 20, agreement_rate_7d: 0.75 },
    kill_switch: { paused: false, source: 'redis' },
    audit_events: [],
    content: {
      total: 42,
      status_distribution: { active: 30, takedown: 2 },
      type_distribution: { article: 40, video: 2 },
    },
  })
  reviewMetricsMock.mockImplementation((days: number) =>
    Promise.resolve(
      days === 1
        ? { period_days: 1, since: null, recent_7d_count: 12, status_distribution: {} }
        : {
            period_days: 7,
            since: null,
            recent_7d_count: 47,
            total_pending: 6,
            crisis_pending: 2,
            status_distribution: { pending: 4, in_review: 2 },
            avg_response_hours_7d: 3.5,
            sla_target_hours: 4,
            sla_met: true,
          }
    )
  )
  adminStatsMock.mockResolvedValue({
    total_users: 128,
    total_counselors: 9,
    today_warnings: 5,
    today_unhandled_warnings: 2,
    total_assessments: 300,
    high_risk_users: 4,
    total_templates: 6,
    active_templates: 5,
    yesterday_users: 120,
    yesterday_warnings: 6,
    yesterday_assessments: 280,
    yesterday_templates: 6,
  })
}

function mountPage() {
  return mount(AdminOpsDashboardPage, { global: { plugins: [i18n] } })
}

describe('AdminOpsDashboardPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockSuccess()
  })

  it('加载总览与复核指标，渲染用户/预警/复核/危机/内容数据', async () => {
    const wrapper = mountPage()
    await flushPromises()

    expect(overviewMock).toHaveBeenCalledTimes(1)
    expect(reviewMetricsMock).toHaveBeenCalledWith(1)
    expect(reviewMetricsMock).toHaveBeenCalledWith(7)
    expect(adminStatsMock).toHaveBeenCalledTimes(1)

    const text = wrapper.text()
    expect(text).toContain('运营看板')
    expect(text).toContain('128')
    expect(text).toContain('今日预警')
    expect(text).toContain('12')
    expect(text).toContain('47')
    expect(text).toContain('3.5 小时')
    expect(text).toContain('SLA 达标（目标 4 小时）')
    expect(text).toContain('42')
    expect(text).toContain('75.0%')
  })

  it('刷新按钮重新拉取全部指标', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as { load: () => Promise<void> }

    await vm.load()
    await flushPromises()
    expect(overviewMock).toHaveBeenCalledTimes(2)
    expect(reviewMetricsMock).toHaveBeenCalledTimes(4)
    expect(adminStatsMock).toHaveBeenCalledTimes(2)
  })

  it('加载失败展示错误态与重试按钮', async () => {
    overviewMock.mockRejectedValueOnce({
      response: { status: 403, data: { detail: '无权访问运营看板' } },
    })
    const wrapper = mountPage()
    await flushPromises()

    expect(wrapper.text()).toContain('无权访问运营看板')
    expect(wrapper.text()).toContain('重试')
  })

  it('无数据时展示空态', async () => {
    overviewMock.mockResolvedValueOnce(null)
    const wrapper = mountPage()
    await flushPromises()
    expect(wrapper.text()).toContain('暂无运营数据')
  })
})
