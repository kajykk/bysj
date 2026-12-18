import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createI18n } from 'vue-i18n'
import zhCN from '@/i18n/locales/zh-CN'

/**
 * R14 回归：任务进度浮层的可访问性。
 *  - 进度条（aria-progressbar-name）必须有可访问名；
 *  - 浮层 region 有名称且 polite 播报。
 */
vi.mock('@/composables/useTaskProgress', async () => {
  const { computed } = await import('vue')
  const task = {
    job_id: 'job-1',
    job_type: 'pdf',
    status: 'completed',
    progress: 100,
    created_at: '2026-12-18T00:00:00',
    updated_at: Date.now(),
  }
  return {
    useTaskProgress: () => ({
      activeTasks: computed(() => []),
      completedTasks: computed(() => [task]),
      failedTasks: computed(() => []),
      hasActiveTasks: computed(() => false),
      clearAll: () => undefined,
      removeTask: () => undefined,
    }),
  }
})

vi.mock('@/composables/useAnalytics', () => ({
  useAnalytics: () => ({ track: () => undefined }),
}))

async function mountNotification() {
  const { default: TaskProgressNotification } = await import('./TaskProgressNotification.vue')
  const i18n = createI18n({
    legacy: false,
    locale: 'zh-CN',
    messages: { 'zh-CN': zhCN },
  })
  return mount(TaskProgressNotification, { global: { plugins: [i18n] } })
}

describe('TaskProgressNotification - R14 可访问性', () => {
  it('region 有可访问名并启用 polite 播报', async () => {
    const wrapper = await mountNotification()
    const region = wrapper.find('.task-progress-notification')
    expect(region.attributes('role')).toBe('region')
    expect(region.attributes('aria-live')).toBe('polite')
    expect(region.attributes('aria-label')).toBe('任务进度')
  })

  it('进度条带可访问名（含任务类型、状态与百分比）', async () => {
    const wrapper = await mountNotification()
    const progress = wrapper.find('[role="progressbar"]')
    expect(progress.exists()).toBe(true)
    const label = progress.attributes('aria-label')
    expect(label).toContain('PDF')
    expect(label).toContain('已完成')
    expect(label).toContain('100%')
  })
})
