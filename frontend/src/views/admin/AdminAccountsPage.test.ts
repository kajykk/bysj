import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import AdminAccountsPage from './AdminAccountsPage.vue'
import i18n from '@/i18n'
import type { AdminAccount } from '@/api/adminAccounts'

const { listMock, updateStatusMock, updateRoleMock, resetPasswordMock, confirmMock, messageSuccessMock, messageErrorMock } = vi.hoisted(() => ({
  listMock: vi.fn(),
  updateStatusMock: vi.fn(),
  updateRoleMock: vi.fn(),
  resetPasswordMock: vi.fn(),
  confirmMock: vi.fn(),
  messageSuccessMock: vi.fn(),
  messageErrorMock: vi.fn(),
}))

const authState = { role: 'admin', user: { id: 1, username: 'self-admin' } }
vi.mock('@/stores/auth', () => ({ useAuthStore: () => authState }))
vi.mock('@/api/adminAccounts', () => ({
  adminAccountsApi: {
    list: listMock,
    create: vi.fn(),
    updateStatus: updateStatusMock,
    updateRole: updateRoleMock,
    resetPassword: resetPasswordMock,
  },
}))
vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<typeof import('element-plus')>()
  return {
    ...actual,
    ElMessage: { success: messageSuccessMock, error: messageErrorMock, warning: vi.fn() },
    ElMessageBox: { confirm: confirmMock },
  }
})

function account(overrides: Partial<AdminAccount> = {}): AdminAccount {
  return {
    id: 2,
    username: 'alice',
    email: 'al***@example.com',
    role: 'user',
    status: 'active',
    tenant_id: 1,
    nickname: 'Alice',
    has_counselor_profile: false,
    must_change_password: true,
    last_login_at: null,
    created_at: '2026-12-01T00:00:00',
    ...overrides,
  }
}

function mountPage() {
  return mount(AdminAccountsPage, {
    global: {
      plugins: [i18n],
      stubs: {
        'el-table': { template: '<div><slot :data="data" /></div>', props: ['data'] },
        'el-table-column': {
          props: ['label'],
          template: '<div class="table-column"><span>{{ label }}</span><slot :row="row" /></div>',
          data() { return { row: account() } },
        },
        'el-pagination': true,
        AccountCreateDialog: true,
        AccountResetPasswordDialog: true,
      },
    },
  })
}

describe('AdminAccountsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    authState.role = 'admin'
    authState.user = { id: 1, username: 'self-admin' }
    listMock.mockResolvedValue({ items: [account(), account({ id: 1, username: 'self-admin', role: 'admin' })], total: 2, page: 1, page_size: 20 })
    updateStatusMock.mockResolvedValue({})
    updateRoleMock.mockResolvedValue({})
    resetPasswordMock.mockResolvedValue({})
    confirmMock.mockResolvedValue('confirm')
  })

  it('loads with pagination and renders accounts / temporary-password state', async () => {
    const wrapper = mountPage()
    await flushPromises()

    expect(listMock).toHaveBeenCalledWith(expect.objectContaining({ page: 1, page_size: 20 }))
    expect(wrapper.text()).toContain('alice')
    expect(wrapper.text()).toContain('待修改')
    expect(wrapper.text()).toContain('账号管理')
  })

  it('shows last-login date when present and “从未登录” when missing', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as { formatDate: (value: string | null) => string }

    expect(vm.formatDate(null)).toBe('从未登录')
    expect(vm.formatDate('2026-12-01T08:30:00')).toContain('2026')
    // 默认桩行的 last_login_at 为 null，页面应渲染“从未登录”而非占位符
    expect(wrapper.text()).toContain('从未登录')
  })

  it('searches by username/email and role/status filters', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      filters: { keyword: string; role: string; status: string }
      handleSearch: () => void
    }
    vm.filters.keyword = 'alice@example.com'
    vm.filters.role = 'user'
    vm.filters.status = 'active'
    vm.handleSearch()
    await flushPromises()

    expect(listMock).toHaveBeenLastCalledWith(expect.objectContaining({
      keyword: 'alice@example.com', role: 'user', status: 'active', page: 1,
    }))
  })

  it('blocks all self-service danger actions for current administrator', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      isSelf: (row: AdminAccount) => boolean
      confirmToggleStatus: (row: AdminAccount) => Promise<void>
      openReset: (row: AdminAccount) => void
    }
    expect(vm.isSelf(account({ id: 1 }))).toBe(true)
    expect(vm.isSelf(account({ id: 2 }))).toBe(false)
    await vm.confirmToggleStatus(account({ id: 1, username: 'self-admin', role: 'admin' }))
    vm.openReset(account({ id: 1 }))
    expect(updateStatusMock).not.toHaveBeenCalled()
    expect(confirmMock).not.toHaveBeenCalled()
  })

  it('confirms status change and refreshes list', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as { confirmToggleStatus: (row: AdminAccount) => Promise<void> }
    await vm.confirmToggleStatus(account())
    await flushPromises()

    expect(confirmMock).toHaveBeenCalled()
    expect(updateStatusMock).toHaveBeenCalledWith(2, 'inactive')
    expect(listMock).toHaveBeenCalledTimes(2)
  })

  it('passes role change to API and surfaces last-admin/business errors', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      handleRoleCommand: (row: AdminAccount, role: string) => Promise<void>
    }
    await vm.handleRoleCommand(account(), 'counselor')
    expect(updateRoleMock).toHaveBeenCalledWith(2, 'counselor')

    updateRoleMock.mockRejectedValueOnce({
      response: { status: 409, data: { error: { message: '必须保留至少一个可用平台管理员', code: 'ACCOUNT_LAST_ADMIN' } } },
    })
    await vm.handleRoleCommand(account({ role: 'admin' }), 'user')
    await flushPromises()
    expect(messageErrorMock).toHaveBeenCalledWith('必须保留至少一个可用平台管理员')
  })

  it('shows list authorization and rate-limit errors in the page alert', async () => {
    listMock.mockRejectedValueOnce({
      response: { status: 403, data: { error: { message: '无权访问账号管理' } } },
    })
    const wrapper = mountPage()
    await flushPromises()
    expect(wrapper.text()).toContain('无权访问账号管理')

    listMock.mockRejectedValueOnce({
      response: { status: 429, data: { error: { message: '请求过于频繁' } } },
    })
    const vm = wrapper.vm as unknown as { loadAccounts: () => Promise<void> }
    await vm.loadAccounts()
    expect(wrapper.text()).toContain('请求过于频繁')
  })

  it('surfaces status conflict and session errors from mutations', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      confirmToggleStatus: (row: AdminAccount) => Promise<void>
    }

    updateStatusMock.mockRejectedValueOnce({
      response: { status: 409, data: { error: { message: '不能停用自己的账号', code: 'ACCOUNT_SELF_PROTECTED' } } },
    })
    await vm.confirmToggleStatus(account())
    expect(messageErrorMock).toHaveBeenCalledWith('不能停用自己的账号')

    updateStatusMock.mockRejectedValueOnce({
      response: { status: 401, data: { error: { message: '登录状态已失效，请重新登录' } } },
    })
    await vm.confirmToggleStatus(account())
    expect(messageErrorMock).toHaveBeenLastCalledWith('登录状态已失效，请重新登录')
  })

  it('only offers admin role creation to super_admin', async () => {
    const wrapper = mountPage()
    await flushPromises()
    let vm = wrapper.vm as unknown as { isSuperAdmin: boolean }
    expect(vm.isSuperAdmin).toBe(false)

    authState.role = 'super_admin'
    const superWrapper = mountPage()
    await flushPromises()
    vm = superWrapper.vm as unknown as { isSuperAdmin: boolean }
    expect(vm.isSuperAdmin).toBe(true)
  })
})
