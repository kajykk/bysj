import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { ElCheckboxGroup, ElSelect, ElTimeSelect } from 'element-plus'
import AlertSettingsCard from './AlertSettingsCard.vue'
import i18n from '@/i18n'
import type { WarningEffectiveSettings, WarningSettingData } from '@/api/userApi'

const { getWarningSettingsMock, updateWarningSettingsMock } = vi.hoisted(() => ({
  getWarningSettingsMock: vi.fn(),
  updateWarningSettingsMock: vi.fn(),
}))

vi.mock('@/api/userApi', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/userApi')>()
  return {
    ...actual,
    userApi: {
      ...actual.userApi,
      getWarningSettings: getWarningSettingsMock,
      updateWarningSettings: updateWarningSettingsMock,
    },
  }
})

const baseSettings: WarningSettingData = {
  notify_channels: { in_app: true, email: true, sms: false, websocket: false },
  threshold_level: 3,
  quiet_hours_start: '22:00',
  quiet_hours_end: '07:00',
}

const makeSettings = (
  effective: WarningEffectiveSettings,
  notEffectiveNotice?: string,
): WarningSettingData => ({
  ...baseSettings,
  effective,
  ...(notEffectiveNotice === undefined ? {} : { not_effective_notice: notEffectiveNotice }),
})

const mountCard = async () => {
  const wrapper = mount(AlertSettingsCard, {
    global: { plugins: [i18n] },
  })
  await flushPromises()
  return wrapper
}

describe('AlertSettingsCard 生效状态', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    getWarningSettingsMock.mockReset()
    updateWarningSettingsMock.mockReset()
    updateWarningSettingsMock.mockResolvedValue({ message: 'ok' })
  })

  it('effective 全 true：三项均显示已生效且可编辑', async () => {
    getWarningSettingsMock.mockResolvedValue(makeSettings({
      threshold_level: true,
      quiet_hours: true,
      notify_channels: true,
    }))
    const wrapper = await mountCard()

    expect(wrapper.get('[data-testid="threshold-effectiveness"]').text()).toContain('阈值设置已生效')
    expect(wrapper.get('[data-testid="quiet-hours-effectiveness"]').text()).toContain('免打扰已生效')
    expect(wrapper.get('[data-testid="channels-effectiveness"]').text()).toContain('渠道过滤已生效')
    expect(wrapper.find('[data-testid="unknown-effectiveness-notice"]').exists()).toBe(false)

    expect(wrapper.findComponent(ElSelect).props('disabled')).toBe(false)
    expect(wrapper.findComponent(ElCheckboxGroup).props('disabled')).toBe(false)
    const timeSelects = wrapper.findAllComponents(ElTimeSelect)
    expect(timeSelects).toHaveLength(2)
    expect(timeSelects.every((select) => select.props('disabled') === false)).toBe(true)

    expect(wrapper.findComponent(ElSelect).props('modelValue')).toBe(3)
    expect(wrapper.findComponent(ElCheckboxGroup).props('modelValue')).toEqual(['in_app', 'email'])
    expect(timeSelects[0].props('modelValue')).toBe('22:00')
    expect(timeSelects[1].props('modelValue')).toBe('07:00')
  })

  it('仅 threshold true：阈值可编辑，免打扰和渠道标注未生效并禁用，保留保存值与更新 API', async () => {
    const notice = '免打扰与渠道过滤未接线，仅存储与回显；threshold_level 已生效。'
    getWarningSettingsMock.mockResolvedValue(makeSettings({
      threshold_level: true,
      quiet_hours: false,
      notify_channels: false,
    }, notice))
    const wrapper = await mountCard()

    expect(wrapper.get('[data-testid="threshold-effectiveness"]').text()).toContain('阈值设置已生效')
    expect(wrapper.get('[data-testid="quiet-hours-effectiveness"]').text()).toContain('未生效·仅保存')
    expect(wrapper.get('[data-testid="channels-effectiveness"]').text()).toContain('未生效·仅保存')
    expect(wrapper.get('[data-testid="server-effectiveness-notice"]').text()).toContain(notice)

    expect(wrapper.findComponent(ElSelect).props('disabled')).toBe(false)
    expect(wrapper.findComponent(ElCheckboxGroup).props('disabled')).toBe(true)
    const timeSelects = wrapper.findAllComponents(ElTimeSelect)
    expect(timeSelects.every((select) => select.props('disabled') === true)).toBe(true)

    expect(wrapper.findComponent(ElSelect).props('modelValue')).toBe(3)
    expect(wrapper.findComponent(ElCheckboxGroup).props('modelValue')).toEqual(['in_app', 'email'])
    expect(timeSelects[0].props('modelValue')).toBe('22:00')
    expect(timeSelects[1].props('modelValue')).toBe('07:00')

    const saveButton = wrapper.findAll('button').find((button) => button.text().includes('保存设置'))
    expect(saveButton).toBeDefined()
    await saveButton!.trigger('click')
    await flushPromises()

    expect(updateWarningSettingsMock).toHaveBeenCalledTimes(1)
    // R05：被禁用（未生效）的 notify_channels / quiet_hours 不进入请求体
    expect(updateWarningSettingsMock).toHaveBeenCalledWith({ threshold_level: 3 })
    const payload = updateWarningSettingsMock.mock.calls[0][0] as Record<string, unknown>
    expect(payload).not.toHaveProperty('notify_channels')
    expect(payload).not.toHaveProperty('quiet_hours_start')
    expect(payload).not.toHaveProperty('quiet_hours_end')
  })

  it('effective 缺失：不默认全部生效，显示服务端为准且不禁用已保存控件', async () => {
    getWarningSettingsMock.mockResolvedValue({ ...baseSettings })
    const wrapper = await mountCard()

    for (const testId of ['threshold-effectiveness', 'quiet-hours-effectiveness', 'channels-effectiveness']) {
      expect(wrapper.get(`[data-testid="${testId}"]`).text()).toBe('生效状态以服务端为准')
    }
    expect(wrapper.find('[data-testid="unknown-effectiveness-notice"]').text()).toContain('请勿将已保存理解为已生效')
    expect(wrapper.text()).not.toContain('阈值设置已生效')

    expect(wrapper.findComponent(ElSelect).props('disabled')).toBe(false)
    expect(wrapper.findComponent(ElCheckboxGroup).props('disabled')).toBe(false)
    expect(wrapper.findAllComponents(ElTimeSelect).every((select) => select.props('disabled') === false)).toBe(true)
    expect(wrapper.findComponent(ElSelect).props('modelValue')).toBe(3)
  })
})

/**
 * R05：保存请求体只包含真正生效（未被禁用）的字段。
 * 历史已存值仍回显，但界面保持禁用，且不会随保存写回请求体。
 */
describe('AlertSettingsCard 保存请求体收敛（R05）', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
    getWarningSettingsMock.mockReset()
    updateWarningSettingsMock.mockReset()
    updateWarningSettingsMock.mockResolvedValue({ message: 'ok' })
  })

  const clickSave = async (wrapper: Awaited<ReturnType<typeof mountCard>>) => {
    const saveButton = wrapper.findAll('button').find((button) => button.text().includes('保存设置'))
    expect(saveButton).toBeDefined()
    await saveButton!.trigger('click')
    await flushPromises()
  }

  it('三种字段全 true：全部生效字段进入请求体', async () => {
    getWarningSettingsMock.mockResolvedValue(makeSettings({
      threshold_level: true,
      quiet_hours: true,
      notify_channels: true,
    }))
    const wrapper = await mountCard()
    await clickSave(wrapper)

    expect(updateWarningSettingsMock).toHaveBeenCalledWith({
      threshold_level: 3,
      notify_channels: { in_app: true, email: true, sms: false, websocket: false },
      quiet_hours_start: '22:00',
      quiet_hours_end: '07:00',
    })
  })

  it('仅 notify_channels 未生效：请求体不含渠道字段，但阈值与免打扰照常提交', async () => {
    getWarningSettingsMock.mockResolvedValue(makeSettings({
      threshold_level: true,
      quiet_hours: true,
      notify_channels: false,
    }))
    const wrapper = await mountCard()
    await clickSave(wrapper)

    expect(updateWarningSettingsMock).toHaveBeenCalledWith({
      threshold_level: 3,
      quiet_hours_start: '22:00',
      quiet_hours_end: '07:00',
    })
    const payload = updateWarningSettingsMock.mock.calls[0][0] as Record<string, unknown>
    expect(payload).not.toHaveProperty('notify_channels')
  })

  it('仅 quiet_hours 未生效：请求体不含免打扰字段', async () => {
    getWarningSettingsMock.mockResolvedValue(makeSettings({
      threshold_level: true,
      quiet_hours: false,
      notify_channels: true,
    }))
    const wrapper = await mountCard()
    await clickSave(wrapper)

    const payload = updateWarningSettingsMock.mock.calls[0][0] as Record<string, unknown>
    expect(payload).toEqual({
      threshold_level: 3,
      notify_channels: { in_app: true, email: true, sms: false, websocket: false },
    })
    expect(payload).not.toHaveProperty('quiet_hours_start')
    expect(payload).not.toHaveProperty('quiet_hours_end')
  })

  it('effective 缺失（服务端未声明）：控件未禁用，按可编辑字段提交', async () => {
    getWarningSettingsMock.mockResolvedValue({ ...baseSettings })
    const wrapper = await mountCard()
    await clickSave(wrapper)

    expect(updateWarningSettingsMock).toHaveBeenCalledWith({
      threshold_level: 3,
      notify_channels: { in_app: true, email: true, sms: false, websocket: false },
      quiet_hours_start: '22:00',
      quiet_hours_end: '07:00',
    })
  })
})
