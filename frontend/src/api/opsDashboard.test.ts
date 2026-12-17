import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('./request', () => ({
  dedupedGet: vi.fn((url: string, config?: unknown) => Promise.resolve({ url, config })),
  requestData: vi.fn(async (promise: Promise<{ data: unknown }>) => {
    const response = await promise
    return response.data
  }),
}))

import { dedupedGet, requestData } from './request'
import { opsDashboardApi } from './opsDashboard'

describe('api/opsDashboard', () => {
  beforeEach(() => vi.clearAllMocks())

  it('overview 调 GET /ops-dashboard/overview 并解包 data', async () => {
    ;(requestData as any).mockResolvedValueOnce({
      generated_at: '2026-12-18T00:00:00',
      review: null,
      crisis: null,
      feedback: null,
      kill_switch: null,
      audit_events: [],
      content: null,
    })
    const res = await opsDashboardApi.overview()
    expect(dedupedGet).toHaveBeenCalledWith('/ops-dashboard/overview')
    expect(res.generated_at).toBe('2026-12-18T00:00:00')
  })

  it('reviewMetrics 默认统计 7 天', async () => {
    ;(requestData as any).mockResolvedValueOnce({ period_days: 7, since: null })
    await opsDashboardApi.reviewMetrics()
    expect(dedupedGet).toHaveBeenCalledWith('/ops-dashboard/review-metrics', {
      params: { days: 7 },
    })
  })

  it('reviewMetrics 支持 days=1 取近 24h 复核量', async () => {
    ;(requestData as any).mockResolvedValueOnce({ period_days: 1, since: null })
    await opsDashboardApi.reviewMetrics(1)
    expect(dedupedGet).toHaveBeenLastCalledWith('/ops-dashboard/review-metrics', {
      params: { days: 1 },
    })
  })

  it('接口 403 时透传异常（由页面统一反馈）', async () => {
    ;(requestData as any).mockRejectedValueOnce(
      Object.assign(new Error('Forbidden'), { response: { status: 403 } })
    )
    await expect(opsDashboardApi.overview()).rejects.toMatchObject({
      response: { status: 403 },
    })
  })
})
