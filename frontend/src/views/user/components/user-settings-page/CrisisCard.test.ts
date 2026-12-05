import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import CrisisCard from './CrisisCard.vue'
import i18n from '@/i18n'
import zhCN from '@/i18n/locales/zh-CN/user'
import enUS from '@/i18n/locales/en-US/user'

const forbiddenValues = [
  '138-0000-0000',
  '李医生',
  'Dr. Li',
  '400-161-9995',
  '010-82951332',
  '400-821-1215',
  'doctorName',
  'doctorDesc',
  'doctorPhone',
]

describe('CrisisCard 通用求助指引', () => {
  beforeEach(() => {
    i18n.global.locale.value = 'zh-CN'
  })

  it('只展示急救/警方与通用求助渠道，不展示虚构医生或热线', () => {
    const wrapper = mount(CrisisCard, {
      global: { plugins: [i18n] },
    })
    const text = wrapper.text()

    expect(text).toContain('120 / 110')
    expect(text).toContain('当地急救或警方')
    expect(text).toContain('学校心理中心')
    expect(text).toContain('可信亲友')
    expect(text).toContain('专业心理机构')
    expect(text).toContain('不代表本机构已配置医生或热线')
    expect(wrapper.find('a[href^="tel:"]').exists()).toBe(false)

    for (const forbidden of forbiddenValues.slice(0, 6)) {
      expect(text).not.toContain(forbidden)
    }
    expect(wrapper.find('.crisis-item--doctor').exists()).toBe(false)
  })

  it('中英文语言包均不再包含虚构医生字段或无来源热线号码', () => {
    const messages = [JSON.stringify(zhCN), JSON.stringify(enUS)]

    for (const serialized of messages) {
      for (const forbidden of forbiddenValues) {
        expect(serialized).not.toContain(forbidden)
      }
    }
  })
})
