import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import AdminContentGovernancePage from './AdminContentGovernancePage.vue'
import i18n from '@/i18n'
import type { PendingContentItem } from '@/api/contentGovernance'

const {
  listPendingMock,
  historyMock,
  reviewMock,
  takedownMock,
  restoreMock,
  messageSuccessMock,
  messageWarningMock,
  messageErrorMock,
} = vi.hoisted(() => ({
  listPendingMock: vi.fn(),
  historyMock: vi.fn(),
  reviewMock: vi.fn(),
  takedownMock: vi.fn(),
  restoreMock: vi.fn(),
  messageSuccessMock: vi.fn(),
  messageWarningMock: vi.fn(),
  messageErrorMock: vi.fn(),
}))

const authState = { role: 'admin' }
vi.mock('@/stores/auth', () => ({ useAuthStore: () => authState }))
vi.mock('@/api/contentGovernance', () => ({
  contentGovernanceApi: {
    listPending: listPendingMock,
    history: historyMock,
    review: reviewMock,
    takedown: takedownMock,
    restore: restoreMock,
  },
}))
vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<typeof import('element-plus')>()
  return {
    ...actual,
    ElMessage: {
      success: messageSuccessMock,
      warning: messageWarningMock,
      error: messageErrorMock,
      info: vi.fn(),
    },
  }
})
// showHttpFeedback 走子路径导入，需单独 mock 才能断言 4xx 文案透传
vi.mock('element-plus/es/components/message/index', () => ({
  ElMessage: {
    success: messageSuccessMock,
    warning: messageWarningMock,
    error: messageErrorMock,
    info: vi.fn(),
  },
}))

function item(overrides: Partial<PendingContentItem> = {}): PendingContentItem {
  return {
    id: 1,
    title: '考前焦虑自助指南',
    content_type: 'article',
    category: 'stress',
    status: 'pending_review',
    created_at: '2026-12-01T08:00:00',
    needs_review_reason: 'pending_review',
    days_since_creation: 17,
    ...overrides,
  }
}

function mountPage() {
  return mount(AdminContentGovernancePage, { global: { plugins: [i18n] } })
}

describe('AdminContentGovernancePage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    authState.role = 'admin'
    listPendingMock.mockResolvedValue({
      items: [
        item(),
        item({
          id: 2,
          title: '睡眠卫生手册',
          status: 'active',
          needs_review_reason: 'overdue_for_review',
          days_since_creation: 120,
        }),
        item({ id: 3, title: '已下架内容', status: 'takedown', needs_review_reason: null }),
      ],
      total: 3,
      page: 1,
      page_size: 20,
      review_cycle_days: 90,
    })
    historyMock.mockResolvedValue({ content_id: 1, history: [], total_events: 0 })
    reviewMock.mockResolvedValue({ content_id: 1, status: 'active' })
    takedownMock.mockResolvedValue({ content_id: 1, status: 'takedown' })
    restoreMock.mockResolvedValue({ content_id: 3, status: 'active' })
  })

  it('加载待审列表并按 page/page_size 请求，渲染摘要与风险标记', async () => {
    const wrapper = mountPage()
    await flushPromises()

    expect(listPendingMock).toHaveBeenCalledWith({ page: 1, page_size: 20 })
    expect(wrapper.text()).toContain('内容治理')
    expect(wrapper.text()).toContain('考前焦虑自助指南')
    expect(wrapper.text()).toContain('超期未复审')
    expect(wrapper.text()).toContain('已 120 天')
  })

  it('状态筛选对当前页数据生效', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      filters: { status: string }
      filteredRows: PendingContentItem[]
    }

    expect(vm.filteredRows).toHaveLength(3)
    vm.filters.status = 'pending_review'
    await flushPromises()
    expect(vm.filteredRows).toHaveLength(1)
    expect(vm.filteredRows[0].id).toBe(1)
  })

  it('审核通过提交备注与复审周期，成功后刷新列表', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      openAction: (row: PendingContentItem, type: string) => void
      reviewNote: string
      submitAction: () => Promise<void>
    }

    vm.openAction(item(), 'review')
    vm.reviewNote = '专业审核通过'
    await vm.submitAction()
    await flushPromises()

    expect(reviewMock).toHaveBeenCalledWith(1, {
      reviewer_note: '专业审核通过',
      review_cycle_days: 90,
    })
    expect(messageSuccessMock).toHaveBeenCalledWith('内容已审核通过')
    expect(listPendingMock).toHaveBeenCalledTimes(2)
  })

  it('下架未填原因时阻止提交并提示；填写后可提交', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      openAction: (row: PendingContentItem, type: string) => void
      reason: string
      submitAction: () => Promise<void>
    }

    vm.openAction(item(), 'takedown')
    await vm.submitAction()
    expect(takedownMock).not.toHaveBeenCalled()
    expect(messageWarningMock).toHaveBeenCalledWith('请填写操作原因')

    vm.reason = '专业审核未通过'
    await vm.submitAction()
    await flushPromises()
    expect(takedownMock).toHaveBeenCalledWith(1, { reason: '专业审核未通过' })
    expect(messageSuccessMock).toHaveBeenCalledWith('内容已下架')
  })

  it('恢复必须填写原因，成功后调用 restore', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      openAction: (row: PendingContentItem, type: string) => void
      reason: string
      submitAction: () => Promise<void>
    }
    const takenDown = item({ id: 3, status: 'takedown', needs_review_reason: null })

    vm.openAction(takenDown, 'restore')
    await vm.submitAction()
    expect(restoreMock).not.toHaveBeenCalled()

    vm.reason = '内容已修订'
    await vm.submitAction()
    await flushPromises()
    expect(restoreMock).toHaveBeenCalledWith(3, { reason: '内容已修订' })
    expect(messageSuccessMock).toHaveBeenCalledWith('内容已恢复')
  })

  it('操作失败时透传后端 4xx 文案', async () => {
    takedownMock.mockRejectedValueOnce({
      response: { status: 409, data: { detail: '内容已处于下架状态' } },
    })
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      openAction: (row: PendingContentItem, type: string) => void
      reason: string
      submitAction: () => Promise<void>
    }

    vm.openAction(item(), 'takedown')
    vm.reason = '重复下架'
    await vm.submitAction()
    await flushPromises()
    expect(messageErrorMock).toHaveBeenCalledWith('内容已处于下架状态')
  })

  it('列表加载失败展示错误态与后端文案', async () => {
    listPendingMock.mockRejectedValueOnce({
      response: { status: 403, data: { detail: '无权访问内容治理' } },
    })
    const wrapper = mountPage()
    await flushPromises()
    expect(wrapper.text()).toContain('无权访问内容治理')
  })

  it('按 content_id 打开历史抽屉并展示审核记录', async () => {
    historyMock.mockResolvedValueOnce({
      content_id: 1,
      history: [
        {
          id: 9,
          action: 'content.review',
          operator_id: 5,
          operator_role: 'admin',
          detail: '{"reviewer_note":"通过"}',
          created_at: '2026-12-10T10:00:00',
        },
      ],
      total_events: 1,
    })
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      historyVisible: boolean
      history: Array<{ action: string }>
      openHistoryById: () => Promise<void>
      historyLookupId: string
    }

    vm.historyLookupId = '1'
    await vm.openHistoryById()
    await flushPromises()

    expect(historyMock).toHaveBeenCalledWith(1)
    expect(vm.historyVisible).toBe(true)
    expect(vm.history).toHaveLength(1)
    expect(vm.history[0].action).toBe('content.review')
  })

  it('非管理员不渲染操作入口', async () => {
    authState.role = 'counselor'
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as { canManage: boolean }

    expect(vm.canManage).toBe(false)
    expect(wrapper.text()).not.toContain('审核通过')
    expect(wrapper.text()).not.toContain('恢复')
  })
})
