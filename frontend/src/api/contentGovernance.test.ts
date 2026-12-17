import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('./request', () => ({
  default: {
    post: vi.fn((url: string, data?: unknown, config?: unknown) => Promise.resolve({ url, data, config })),
  },
  dedupedGet: vi.fn((url: string, config?: unknown) => Promise.resolve({ url, config })),
  requestData: vi.fn(async (promise: Promise<{ data: unknown }>) => {
    const response = await promise
    return response.data
  }),
}))

import request, { dedupedGet, requestData } from './request'
import { contentGovernanceApi } from './contentGovernance'

describe('api/contentGovernance', () => {
  beforeEach(() => vi.clearAllMocks())

  it('listPending 按后端 page/page_size 分页参数请求待审列表', async () => {
    ;(requestData as any).mockResolvedValueOnce({
      items: [],
      total: 0,
      page: 2,
      page_size: 20,
      review_cycle_days: 90,
    })
    const res = await contentGovernanceApi.listPending({ page: 2, page_size: 20 })
    expect(dedupedGet).toHaveBeenCalledWith('/content-governance/pending', {
      params: { page: 2, page_size: 20 },
    })
    expect(res.review_cycle_days).toBe(90)
  })

  it('review 提交审核备注与复审周期到 POST /{id}/review', async () => {
    ;(requestData as any).mockResolvedValueOnce({ content_id: 7, status: 'active' })
    const res = await contentGovernanceApi.review(7, {
      reviewer_note: '内容合规，通过',
      review_cycle_days: 90,
    })
    expect(request.post).toHaveBeenCalledWith('/content-governance/7/review', {
      reviewer_note: '内容合规，通过',
      review_cycle_days: 90,
    })
    expect(res.status).toBe('active')
  })

  it('takedown / restore 均携带必填原因', async () => {
    ;(requestData as any).mockResolvedValueOnce({ content_id: 7, status: 'takedown' })
    await contentGovernanceApi.takedown(7, { reason: '专业审核未通过' })
    expect(request.post).toHaveBeenCalledWith('/content-governance/7/takedown', {
      reason: '专业审核未通过',
    })

    ;(requestData as any).mockResolvedValueOnce({ content_id: 7, status: 'active' })
    await contentGovernanceApi.restore(7, { reason: '内容已修订' })
    expect(request.post).toHaveBeenCalledWith('/content-governance/7/restore', {
      reason: '内容已修订',
    })
  })

  it('history 按 content_id 查询审核历史', async () => {
    ;(requestData as any).mockResolvedValueOnce({
      content_id: 7,
      history: [],
      total_events: 0,
    })
    await contentGovernanceApi.history(7)
    expect(dedupedGet).toHaveBeenCalledWith('/content-governance/history/7')
  })

  it('接口 403 时透传异常（由页面统一反馈）', async () => {
    ;(requestData as any).mockRejectedValueOnce(
      Object.assign(new Error('Forbidden'), { response: { status: 403 } })
    )
    await expect(contentGovernanceApi.listPending()).rejects.toMatchObject({
      response: { status: 403 },
    })
  })
})
