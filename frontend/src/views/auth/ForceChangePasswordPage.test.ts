import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import ForceChangePasswordPage from './ForceChangePasswordPage.vue'
import i18n from '@/i18n'

const { changePasswordMock, loginMock, logoutMock, replaceMock, messageSuccessMock } = vi.hoisted(() => ({
  changePasswordMock: vi.fn(),
  loginMock: vi.fn(),
  logoutMock: vi.fn(),
  replaceMock: vi.fn(),
  messageSuccessMock: vi.fn(),
}))

vi.mock('@/api/auth', () => ({
  authApi: { changePassword: changePasswordMock },
}))
vi.mock('@/stores/auth', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/stores/auth')>()
  return {
    ...actual,
    useAuthStore: () => ({
      user: { id: 7, username: 'temporary-user', role: 'user' },
      login: loginMock,
      logout: logoutMock,
      setMustChangePassword: vi.fn(),
    }),
  }
})
vi.mock('vue-router', () => ({
  useRouter: () => ({ replace: replaceMock }),
}))
vi.mock('element-plus/es/components/message/index', () => ({
  ElMessage: { success: messageSuccessMock, error: vi.fn(), warning: vi.fn() },
}))

describe('ForceChangePasswordPage', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    changePasswordMock.mockResolvedValue({ message: 'ok' })
    loginMock.mockResolvedValue({ access_token: 'new', user: { id: 7, username: 'temporary-user', role: 'user' } })
    logoutMock.mockResolvedValue(undefined)
    replaceMock.mockResolvedValue(undefined)
  })

  it('submits old/new password then re-authenticates and enters role home', async () => {
    const wrapper = mount(ForceChangePasswordPage, {
      global: { plugins: [i18n], stubs: { 'el-alert': true } },
    })
    const vm = wrapper.vm as unknown as {
      form: { oldPassword: string; newPassword: string; confirmPassword: string }
      handleSubmit: () => Promise<void>
    }
    vm.form.oldPassword = 'TempPass123!'
    vm.form.newPassword = 'NewPass456!'
    vm.form.confirmPassword = 'NewPass456!'
    await vm.handleSubmit()
    await flushPromises()

    expect(changePasswordMock).toHaveBeenCalledWith({
      old_password: 'TempPass123!', new_password: 'NewPass456!',
    })
    expect(loginMock).toHaveBeenCalledWith('temporary-user', 'NewPass456!')
    expect(replaceMock).toHaveBeenCalledWith('/user/dashboard')
  })

  it('does not submit mismatched confirmation or clear restriction', async () => {
    const wrapper = mount(ForceChangePasswordPage, { global: { plugins: [i18n] } })
    const vm = wrapper.vm as unknown as {
      form: { oldPassword: string; newPassword: string; confirmPassword: string }
      handleSubmit: () => Promise<void>
    }
    vm.form.oldPassword = 'TempPass123!'
    vm.form.newPassword = 'NewPass456!'
    vm.form.confirmPassword = 'Different789!'
    await vm.handleSubmit()
    await flushPromises()

    expect(changePasswordMock).not.toHaveBeenCalled()
    expect(loginMock).not.toHaveBeenCalled()
    expect(replaceMock).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('两次输入密码不一致')
  })

  it('shows backend error and does not navigate when old password is wrong', async () => {
    changePasswordMock.mockRejectedValue({
      response: { status: 400, data: { error: { message: '当前密码错误' } } },
    })
    const wrapper = mount(ForceChangePasswordPage, { global: { plugins: [i18n] } })
    const vm = wrapper.vm as unknown as {
      form: { oldPassword: string; newPassword: string; confirmPassword: string }
      handleSubmit: () => Promise<void>
    }
    vm.form.oldPassword = 'WrongPass123!'
    vm.form.newPassword = 'NewPass456!'
    vm.form.confirmPassword = 'NewPass456!'
    await vm.handleSubmit()
    await flushPromises()

    expect(wrapper.text()).toContain('当前密码错误')
    expect(loginMock).not.toHaveBeenCalled()
    expect(replaceMock).not.toHaveBeenCalled()
  })

  it('locks completed form after relogin failure and offers a recoverable login route', async () => {
    loginMock.mockRejectedValueOnce({
      response: { status: 429, data: { error: { message: '登录尝试过于频繁' } } },
    })
    const wrapper = mount(ForceChangePasswordPage, { global: { plugins: [i18n] } })
    const vm = wrapper.vm as unknown as {
      form: { oldPassword: string; newPassword: string; confirmPassword: string }
      passwordChangeCompleted: boolean
      handleSubmit: () => Promise<void>
      goToLogin: () => Promise<void>
    }
    vm.form.oldPassword = 'TempPass123!'
    vm.form.newPassword = 'NewPass456!'
    vm.form.confirmPassword = 'NewPass456!'
    await vm.handleSubmit()
    await flushPromises()

    expect(vm.passwordChangeCompleted).toBe(true)
    expect(wrapper.text()).toContain('自动建立新会话失败')
    expect(wrapper.text()).toContain('前往登录页重新登录')

    await vm.handleSubmit()
    expect(changePasswordMock).toHaveBeenCalledTimes(1)

    await vm.goToLogin()
    expect(logoutMock).toHaveBeenCalledTimes(1)
    expect(replaceMock).toHaveBeenCalledWith('/login')
    expect(vm.form.oldPassword).toBe('')
    expect(vm.form.newPassword).toBe('')
    expect(vm.form.confirmPassword).toBe('')
  })

  it('leaves the restricted page even when standalone logout request fails', async () => {
    logoutMock.mockRejectedValueOnce(new Error('network unavailable'))
    const wrapper = mount(ForceChangePasswordPage, { global: { plugins: [i18n] } })
    const vm = wrapper.vm as unknown as { handleLogout: () => Promise<void> }

    await vm.handleLogout()
    expect(logoutMock).toHaveBeenCalledTimes(1)
    expect(replaceMock).toHaveBeenCalledWith('/login')
  })
})
