import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import AccountCreateDialog from './AccountCreateDialog.vue'
import AccountResetPasswordDialog from './AccountResetPasswordDialog.vue'
import i18n from '@/i18n'

const { createMock, resetMock } = vi.hoisted(() => ({
  createMock: vi.fn(),
  resetMock: vi.fn(),
}))
vi.mock('@/api/adminAccounts', () => ({
  adminAccountsApi: { create: createMock, resetPassword: resetMock },
}))

const global = {
  plugins: [i18n],
  stubs: {
    'el-dialog': { template: '<div><slot /><slot name="footer" /></div>' },
    'el-form': { template: '<form @submit.prevent><slot /></form>' },
    'el-form-item': { template: '<div><slot /></div>' },
    'el-input': true,
    'el-select': true,
    'el-option': true,
    'el-alert': true,
  },
}

describe('account dialog submissions', () => {
  beforeEach(() => vi.clearAllMocks())

  it('creates counselor with profile fields and emits created/close', async () => {
    createMock.mockResolvedValue({})
    const wrapper = mount(AccountCreateDialog, {
      props: { modelValue: true, canCreateAdmin: false },
      global,
    })
    const vm = wrapper.vm as unknown as {
      form: Record<string, string>
      formRef: { validate: () => Promise<boolean> }
      handleSubmit: () => Promise<void>
    }
    vm.formRef = { validate: async () => true }
    Object.assign(vm.form, {
      username: 'counselor-new',
      email: 'counselor@example.com',
      password: 'TempPass123!',
      role: 'counselor',
      nickname: 'New Counselor',
      licenseNumber: ' LIC-9 ',
      specialty: 'anxiety',
    })
    await vm.handleSubmit()
    await flushPromises()

    expect(createMock).toHaveBeenCalledWith(expect.objectContaining({
      username: 'counselor-new',
      email: 'counselor@example.com',
      role: 'counselor',
      nickname: 'New Counselor',
      license_number: 'LIC-9',
      specialty: 'anxiety',
    }))
    expect(wrapper.emitted('created')).toHaveLength(1)
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([false])
  })

  it('emits sanitized conflict error from create API', async () => {
    createMock.mockRejectedValue({
      response: { status: 409, data: { error: { message: '用户名或邮箱已存在' } } },
    })
    const wrapper = mount(AccountCreateDialog, {
      props: { modelValue: true, canCreateAdmin: true }, global,
    })
    const vm = wrapper.vm as unknown as {
      form: Record<string, string>
      formRef: { validate: () => Promise<boolean> }
      handleSubmit: () => Promise<void>
    }
    vm.formRef = { validate: async () => true }
    Object.assign(vm.form, {
      username: 'duplicate', email: 'dup@example.com', password: 'TempPass123!', role: 'user',
    })
    await vm.handleSubmit()
    await flushPromises()
    expect(wrapper.emitted('failed')?.[0]).toEqual(['用户名或邮箱已存在'])
    expect(wrapper.emitted('created')).toBeUndefined()
  })

  it('resets password for selected account and emits reset', async () => {
    resetMock.mockResolvedValue({})
    const account = {
      id: 42, username: 'target', email: 'ta***@example.com', role: 'user', status: 'active',
      tenant_id: 1, nickname: null, has_counselor_profile: false, must_change_password: false,
      last_login_at: null, created_at: null,
    }
    const wrapper = mount(AccountResetPasswordDialog, {
      props: { modelValue: true, account }, global,
    })
    const vm = wrapper.vm as unknown as {
      form: { password: string; confirm: string }
      formRef: { validate: () => Promise<boolean> }
      handleSubmit: () => Promise<void>
    }
    vm.formRef = { validate: async () => true }
    vm.form.password = 'NewTempPass456!'
    vm.form.confirm = 'NewTempPass456!'
    await vm.handleSubmit()
    await flushPromises()

    expect(resetMock).toHaveBeenCalledWith(42, 'NewTempPass456!')
    expect(wrapper.emitted('reset')).toHaveLength(1)
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual([false])
  })
})
