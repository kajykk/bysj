// frontend/src/views/admin/AdminReportsPage.test.ts
import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { isTerminalStatus, validateBatchExcelInput, defaultPdfForm } from './utils/reportsUtils'
import AdminReportsPage from './AdminReportsPage.vue'
import i18n from '@/i18n'

const {
  listTemplatesMock,
  listPdfJobsMock,
  batchExportMock,
  createAsyncMock,
  getExcelStatusMock,
  downloadExcelMock,
  downloadBlobMock,
  messageSuccessMock,
  messageInfoMock,
  messageWarningMock,
  showFeedbackMock,
} = vi.hoisted(() => ({
  listTemplatesMock: vi.fn(),
  listPdfJobsMock: vi.fn(),
  batchExportMock: vi.fn(),
  createAsyncMock: vi.fn(),
  getExcelStatusMock: vi.fn(),
  downloadExcelMock: vi.fn(),
  downloadBlobMock: vi.fn(),
  messageSuccessMock: vi.fn(),
  messageInfoMock: vi.fn(),
  messageWarningMock: vi.fn(),
  showFeedbackMock: vi.fn(),
}))

vi.mock('@/api/reportsApi', () => ({
  reportsApi: {
    listReportTemplates: listTemplatesMock,
    listPdfJobs: listPdfJobsMock,
    batchExportExcel: batchExportMock,
    createBatchExportExcelAsync: createAsyncMock,
    getExcelJobStatus: getExcelStatusMock,
    downloadExcelJob: downloadExcelMock,
    generateUserRiskPdfSync: vi.fn(),
    generateUserRiskPdfAsync: vi.fn(),
    getPdfJobStatus: vi.fn(),
    downloadPdf: vi.fn(),
  },
}))
vi.mock('@/utils/exportUtils', () => ({ downloadBlob: downloadBlobMock }))
vi.mock('@/utils/httpFeedback', () => ({ showHttpFeedback: showFeedbackMock }))
vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<typeof import('element-plus')>()
  return {
    ...actual,
    ElMessage: {
      success: messageSuccessMock,
      info: messageInfoMock,
      warning: messageWarningMock,
      error: vi.fn(),
    },
  }
})

describe('AdminReportsPage 逻辑', () => {
  it('isTerminalStatus 终态判定', () => {
    expect(isTerminalStatus('completed')).toBe(true)
    expect(isTerminalStatus('failed')).toBe(true)
    expect(isTerminalStatus('running')).toBe(false)
    expect(isTerminalStatus('queued')).toBe(false)
  })
  it('validateBatchExcelInput 合法数组', () => {
    const r = validateBatchExcelInput('[{"a":1}]')
    expect(r.ok).toBe(true)
    expect(r.data).toHaveLength(1)
  })
  it('validateBatchExcelInput 非数组拒绝', () => {
    expect(validateBatchExcelInput('{}').ok).toBe(false)
  })
  it('validateBatchExcelInput 超 1000 行拒绝', () => {
    const big = JSON.stringify(Array(1001).fill({ a: 1 }))
    expect(validateBatchExcelInput(big).ok).toBe(false)
  })
  it('validateBatchExcelInput 非法 JSON 拒绝', () => {
    expect(validateBatchExcelInput('not json').ok).toBe(false)
  })
  it('defaultPdfForm 含必填 user_id', () => {
    const f = defaultPdfForm()
    expect(f).toHaveProperty('user_id')
    expect(f).toHaveProperty('recommendations')
  })
})

describe('AdminReportsPage 异步 Excel 导出', () => {
  let intervalSpy: ReturnType<typeof vi.spyOn>
  let clearIntervalSpy: ReturnType<typeof vi.spyOn>
  let intervalCallback: (() => void) | null = null

  function mountPage() {
    return mount(AdminReportsPage, { global: { plugins: [i18n] } })
  }

  beforeEach(() => {
    vi.clearAllMocks()
    intervalCallback = null
    listTemplatesMock.mockResolvedValue({ templates: [], total: 0 })
    listPdfJobsMock.mockResolvedValue({ jobs: [], total: 0 })
    batchExportMock.mockResolvedValue(new Blob())
    downloadExcelMock.mockResolvedValue(new Blob())
    createAsyncMock.mockResolvedValue({ job_id: 'e1', status: 'queued' })
    // 拦截轮询定时器，测试内手动触发一次 tick，避免真实等待
    intervalSpy = vi.spyOn(globalThis, 'setInterval').mockImplementation(((cb: () => void) => {
      intervalCallback = cb
      return 1
    }) as unknown as typeof setInterval)
    clearIntervalSpy = vi.spyOn(globalThis, 'clearInterval').mockImplementation(() => undefined)
  })

  afterEach(() => {
    intervalSpy.mockRestore()
    clearIntervalSpy.mockRestore()
  })

  it('创建 → 轮询完成 → 下载闭环', async () => {
    getExcelStatusMock.mockResolvedValue({
      id: 'e1',
      status: 'completed',
      filename: 'r.xlsx',
      progress: 100,
      created_at: '2026-12-18T00:00:00',
    })
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      excelInput: string
      excelFilename: string
      excelJob: { id: string; status: string } | null
      createAsyncExcel: () => Promise<void>
      downloadAsyncExcel: () => Promise<void>
    }

    vm.excelInput = '[{"a":1}]'
    vm.excelFilename = 'r.xlsx'
    await vm.createAsyncExcel()
    await flushPromises()

    expect(createAsyncMock).toHaveBeenCalledWith({
      data: [{ data: { a: 1 } }],
      columns: [],
      filename: 'r.xlsx',
    })
    expect(messageInfoMock).toHaveBeenCalled()
    expect(intervalCallback).toBeTypeOf('function')

    // 触发一次轮询：状态直接完成
    intervalCallback!()
    await flushPromises()
    expect(getExcelStatusMock).toHaveBeenCalledWith('e1')
    expect(messageSuccessMock).toHaveBeenCalledWith('Excel 已生成，可下载')
    expect(vm.excelJob?.status).toBe('completed')
    expect(clearIntervalSpy).toHaveBeenCalled()

    await vm.downloadAsyncExcel()
    expect(downloadExcelMock).toHaveBeenCalledWith('e1')
    expect(downloadBlobMock).toHaveBeenCalledWith(expect.any(Blob), 'r.xlsx')

    wrapper.unmount()
  })

  it('失败展示错误并可重试', async () => {
    getExcelStatusMock.mockResolvedValueOnce({
      id: 'e1',
      status: 'failed',
      filename: 'r.xlsx',
      progress: 0,
      created_at: '2026-12-18T00:00:00',
      error: 'Excel 生成异常',
    })
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as {
      excelInput: string
      excelError: string
      excelJob: { status: string } | null
      createAsyncExcel: () => Promise<void>
    }

    vm.excelInput = '[{"a":1}]'
    await vm.createAsyncExcel()
    await flushPromises()
    intervalCallback!()
    await flushPromises()

    expect(vm.excelJob?.status).toBe('failed')
    expect(vm.excelError).toBe('Excel 生成异常')
    expect(wrapper.text()).toContain('Excel 生成异常')

    await vm.createAsyncExcel()
    await flushPromises()
    expect(createAsyncMock).toHaveBeenCalledTimes(2)

    wrapper.unmount()
  })

  it('非法 JSON 阻止创建异步任务', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as { excelInput: string; createAsyncExcel: () => Promise<void> }

    vm.excelInput = 'not json'
    await vm.createAsyncExcel()
    expect(createAsyncMock).not.toHaveBeenCalled()
    expect(messageWarningMock).toHaveBeenCalled()

    wrapper.unmount()
  })

  it('同步导出路径保持可用（无回归）', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as { excelInput: string; exportExcel: () => Promise<void> }

    vm.excelInput = '[{"a":1}]'
    await vm.exportExcel()
    await flushPromises()

    expect(batchExportMock).toHaveBeenCalled()
    expect(downloadBlobMock).toHaveBeenCalled()

    wrapper.unmount()
  })

  it('组件卸载时清理轮询定时器', async () => {
    const wrapper = mountPage()
    await flushPromises()
    const vm = wrapper.vm as unknown as { excelInput: string; createAsyncExcel: () => Promise<void> }

    vm.excelInput = '[{"a":1}]'
    await vm.createAsyncExcel()
    await flushPromises()
    expect(intervalCallback).toBeTypeOf('function')

    vi.clearAllMocks()
    wrapper.unmount()
    expect(clearIntervalSpy).toHaveBeenCalled()
  })
})
