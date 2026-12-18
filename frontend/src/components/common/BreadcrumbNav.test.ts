import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createI18n } from 'vue-i18n'
import zhCN from '@/i18n/locales/zh-CN'

/**
 * R14 回归：面包屑必须渲染 i18n 译文，而不是路由 meta.title 里的 key。
 * 改前页面顶部实际显示 `nav.admin.opsDashboard` 这类原始 key。
 */
const matched = vi.hoisted(() => [
  { path: '/admin', meta: { title: 'nav.admin.home' } },
  { path: '/admin/ops-dashboard', meta: { title: 'nav.admin.opsDashboard' } },
])

vi.mock('vue-router', () => ({
  useRoute: () => ({ matched }),
}))

async function mountBreadcrumb() {
  const { default: BreadcrumbNav } = await import('./BreadcrumbNav.vue')
  const i18n = createI18n({
    legacy: false,
    locale: 'zh-CN',
    messages: { 'zh-CN': zhCN },
  })
  return mount(BreadcrumbNav, { global: { plugins: [i18n] } })
}

describe('BreadcrumbNav - R14 可访问性与 i18n', () => {
  it('渲染译文而非 i18n key', async () => {
    const wrapper = await mountBreadcrumb()
    const text = wrapper.text()
    expect(text).toContain('首页')
    expect(text).toContain('运营看板')
    expect(text).not.toContain('nav.admin.opsDashboard')
  })

  it('为面包屑容器提供可访问名', async () => {
    const wrapper = await mountBreadcrumb()
    expect(wrapper.find('.breadcrumb-nav').attributes('aria-label')).toBe('面包屑导航')
  })

  it('meta.title 不是 i18n key 时按原文回退', async () => {
    matched.push({ path: '/legacy', meta: { title: '历史页面' } })
    const wrapper = await mountBreadcrumb()
    expect(wrapper.text()).toContain('历史页面')
    matched.pop()
  })
})
