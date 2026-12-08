import axios, { AxiosError, type AxiosRequestConfig, type AxiosResponse, type InternalAxiosRequestConfig } from 'axios'
// R-003 修复：基础文件 (请求层) 显式导入 ElMessage，避免依赖 unplugin-auto-import
// 隐式注入导致测试环境需 globalThis hack、生产环境配置失效时静默失败的可靠性问题。
// 页面/组件层仍可使用 auto-import，仅基础文件强制显式导入以保障运行时确定性。
// P1-1 性能优化：改用子路径导入，避免从 element-plus 根入口拉入全量组件
import { ElMessage } from 'element-plus/es/components/message/index'
import type { ApiResponse } from '@/types/api'
import { normalizePageResult, type UnifiedPageResult } from '@/types/contracts'
import { clearStoredAuth, getStoredToken, setStoredAuth } from '@/utils/authStorage'
import { getNetworkErrorMessage, normalizeHttpErrorInfo } from '@/utils/httpError'
import { logger } from '@/utils/logger'
import { broadcastAuthSync } from '@/utils/authBroadcast'
import { API_BASE_URL } from './base'
import i18n from '@/i18n'

const t = i18n.global.t.bind(i18n.global)

// H-FE-8 修复：扩展 config 类型，支持 bypassDedupe 选项（H-FE-2）
export type DedupeableRequestConfig = InternalAxiosRequestConfig & {
  _retry?: boolean
  bypassDedupe?: boolean
}

// P1-12 修复：RFC 9110 §9.2.2 定义的幂等方法集合。
// 401 静默刷新后仅对这些方法自动重放原请求；POST/PATCH 不幂等，重放有重复提交风险。
const IDEMPOTENT_METHODS: ReadonlySet<string> = new Set([
  'get',
  'head',
  'options',
  'trace',
  'put',
  'delete'
])

export const DEFAULT_API_TIMEOUT_MS = 60000
export const LONG_RUNNING_API_TIMEOUT_MS = 420000

const request = axios.create({
  baseURL: API_BASE_URL,
  timeout: DEFAULT_API_TIMEOUT_MS
})

// H-15 修复：检查 _retry 标志跳过，避免覆盖 refresh 请求中清空的 Authorization 头
request.interceptors.request.use((config: InternalAxiosRequestConfig & { _retry?: boolean }) => {
  if (config._retry) {
    return config
  }
  const token = getStoredToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

let isRefreshing = false
// FH-01 修复：为 pending 请求增加防御性超时。
// 即使 refreshAccessToken 出现未预期异常导致 Promise 永不 settle，
// pending 请求也会在 DEFENSIVE_PENDING_TIMEOUT_MS 后被拒绝，避免无限挂起。
// C-FE-3 修复：原值 15000 短于 DEFAULT_API_TIMEOUT_MS(60s)/LONG_RUNNING_API_TIMEOUT_MS(420s)，
// 导致长超时任务在 15s 后被拒绝但 refresh 仍在进行，后续重试永远无法完成。设为 65000 对齐默认超时。
// 注意: 420s 长超时请求若恰在 refresh 期间进入 pending 队列, 理论上会在 65s 时被防御性拒绝;
// 由于 refreshAccessToken 自身有 10s 独立超时, 该窗口仅在 refresh 异常挂起 (不应发生) 时出现,
// 属可接受的故障路径 (宁可快速失败也不无限挂起), 故不按 420s 对齐。
const DEFENSIVE_PENDING_TIMEOUT_MS = 65000
type PendingEntry = {
  resolve: (value: unknown) => void
  reject: (reason?: unknown) => void
  request: InternalAxiosRequestConfig & { _retry?: boolean }
  timer: ReturnType<typeof setTimeout> | null
}
let pendingRequests: PendingEntry[] = []

export async function refreshAccessToken(): Promise<string | null> {
  // 安全修复：refresh_token 由后端 HttpOnly Cookie 管理，不再从 localStorage 读取
  // 浏览器会自动随请求发送 Cookie（withCredentials 或同源场景）
  // 后端 /auth/refresh 端点优先从 Cookie 读取 refresh_token

  try {
    // P1-E 修复：使用封装的 request 实例替代裸 axios.post，
    // 确保统一 baseURL/timeout/拦截器配置；通过 _retry=true 避免 401 重试递归
    // token 刷新需要独立超时，避免在全局 60s 超时下卡住后续请求
    // C-FE-2 修复：删除 headers: { Authorization: '' }。
    // 原实现发送空字符串 Authorization 头，部分后端将空值视为非法 token 返回 401，
    // 导致刷新永远失败。_retry=true 已让请求拦截器跳过 token 注入（见上方 if (config._retry) return config），
    // 无需再手动清空头。refresh_token 仅通过 HttpOnly Cookie 传递。
    //
    // REV-2026-10-20 (S1)：这里必须传**相对路径**。request 实例已配置 baseURL='/api/v1'，
    // axios 会对非绝对 URL 再拼一次 baseURL；原写法 buildApiUrl('/auth/refresh')
    // 返回 '/api/v1/auth/refresh'，最终请求 URL 变成 '/api/v1/api/v1/auth/refresh'，
    // 后端无此路由 ⇒ 每次静默续期 404，access token 到期后用户必被踢回登录页。
    // 还原为 '/auth/refresh' 后由 axios 拼接出唯一一层前缀。
    const { data } = await request.post('/auth/refresh', {}, {
      _retry: true,
      timeout: 10000,
      withCredentials: true, // 确保发送 HttpOnly Cookie
    } as InternalAxiosRequestConfig & { _retry?: boolean })
    const newToken = data?.data?.access_token
    if (!newToken) return null

    // refresh_token 由后端通过 Set-Cookie 响应头更新，前端无需存储。
    // refresh 响应保持既有最小契约；本人资料由 auth store 的 syncProfile 同步。
    setStoredAuth({ token: newToken })
    broadcastAuthSync({ token: newToken })
    return newToken
  } catch (error) {
    // P2-C 修复：记录 token 刷新失败原因，便于排查网络/服务异常（不改变返回 null 的行为）
    // N4: 统一走 logger，生产环境经 Sentry 上报（console 已被 esbuild drop）
    logger.warn('[refreshAccessToken] token refresh failed:', error)
    return null
  }
}

function flushPendingRequests(token: string) {
  pendingRequests.forEach(({ resolve, request: originalRequest, timer }) => {
    if (timer) clearTimeout(timer)
    originalRequest.headers.Authorization = `Bearer ${token}`
    resolve(request(originalRequest))
  })
  pendingRequests = []
}

function rejectPendingRequests(error: unknown) {
  pendingRequests.forEach(({ reject, timer }) => {
    if (timer) clearTimeout(timer)
    reject(error)
  })
  pendingRequests = []
}

let isUnauthorizedRedirecting = false

// 循环依赖治理：通过回调注入 router.replace，取代原先的动态 import('@/router')。
// 原动态 import 与 router/index.ts -> @/api/request 的静态 import 形成循环依赖
// （madge 报告 22 条相关循环）。改由 main.ts 在启动时注入回调，request.ts 不再静态或动态依赖 @/router，
// 所有以 request.ts -> router 为枢纽的循环均被打破。
type RedirectHandler = () => void
type PasswordChangeRequiredHandler = () => void
let redirectHandler: RedirectHandler | null = null
let passwordChangeRequiredHandler: PasswordChangeRequiredHandler | null = null

export function setRedirectToLogin(handler: RedirectHandler | null): void {
  redirectHandler = handler
}

export function setPasswordChangeRequiredHandler(handler: PasswordChangeRequiredHandler | null): void {
  passwordChangeRequiredHandler = handler
}

// M-FE-4 修复：导出复位函数，供 router.afterEach 在导航完成后复位标志，
// 避免标志永久置位导致后续合法 401 跳转被抑制
export function resetUnauthorizedRedirecting() {
  isUnauthorizedRedirecting = false
}

function clearAuthState() {
  clearStoredAuth()
  broadcastAuthSync({ token: '', refreshToken: '', user: null })
}

function redirectToLogin(message = t('errorPolicy.loginExpired')) {
  if (!isUnauthorizedRedirecting && window.location.pathname !== '/login') {
    isUnauthorizedRedirecting = true
    ElMessage.warning(message)
    // 通过注入的回调执行跳转，避免直接依赖 @/router 形成循环依赖
    if (redirectHandler) {
      redirectHandler()
    } else {
      // 兜底：尚未注入回调时（理论上 main.ts 已在 mount 前注入），回退到硬跳转以避免卡死
      // R-002 修复：保留完整 URL（pathname + search + hash），登录后可恢复 query/hash 上下文。
      const { pathname, search, hash } = window.location
      window.location.assign(`/login?redirect=${encodeURIComponent(pathname + search + hash)}`)
    }
  }
}

request.interceptors.response.use(
  (response) => {
    isUnauthorizedRedirecting = false
    return response
  },
  async (error: AxiosError<{ detail?: string; message?: string }>) => {
    // BUG-005 修复：传空 fallback，让 detail 在后端未返回具体错误时为空字符串，
    // 这样下方状态码特定提示（'无权限执行该操作' 等）才能通过 `detail || '...'` 生效。
    // 原实现传 '请求失败' 作为 fallback，detail 永远非空，状态码特定提示变为死代码。
    const { status, detail } = normalizeHttpErrorInfo(error, '')
    const errorCode = (error as AxiosError<{ error?: { code?: string } }> | null)?.response?.data?.error?.code
    if (status === 403 && errorCode === 'PASSWORD_CHANGE_REQUIRED') {
      // 不改 token、不清登录态：用户仍需用当前会话访问改密接口。
      if (window.location.pathname !== '/change-password') {
        passwordChangeRequiredHandler?.()
      }
      return Promise.reject(error)
    }
    const originalRequest = error.config as InternalAxiosRequestConfig & { _retry?: boolean }

    // SEC-FIX (H2): 认证类端点的 401 是业务错误（如密码错误），
    // 不应触发静默刷新、清除登录态或“会话过期”跳转，直接透传给页面层展示真实错误。
    // 允许可选尾斜杠 (/auth/login/ 也视为认证业务端点), 防止 URL 风格变化时误判。
    // 注意: change-password 不在此列——该端点的 401 只会来自过期 access token
    // (旧密码错误返回 400), 应正常走刷新流程而非透传。
    const AUTH_BUSINESS_ENDPOINT_PATTERN = /\/auth\/(login|register|logout|refresh|request-reset|reset-password)\/?(\?|$)/
    const isAuthBusinessEndpoint = AUTH_BUSINESS_ENDPOINT_PATTERN.test(originalRequest?.url ?? '')
    if (status === 401 && isAuthBusinessEndpoint) {
      return Promise.reject(error)
    }

    if (status === 401 && originalRequest && !originalRequest._retry) {
      // P1-12 修复：401 静默刷新后，只对**幂等方法**自动重放原请求。
      // RFC 9110 §9.2.2 幂等方法：GET/HEAD/OPTIONS/TRACE/PUT/DELETE。
      // POST/PATCH 不幂等——若首次请求实际已被服务端处理（响应丢失、超时后
      // 才拿到 401），重放会造成重复提交（重复创建危机事件/重复发送通知）。
      // 非幂等方法改为：后台刷新 token 修复会话，但不重放，把准确的
      // "请再次提交"提示交给页面层，由用户决定是否重发。
      const method = String(originalRequest.method ?? 'get').toLowerCase()
      if (!IDEMPOTENT_METHODS.has(method)) {
        originalRequest._retry = true
        const retryMessage = t('errorPolicy.sessionRefreshedRetrySubmit')
        // 后台刷新：修复会话供后续请求使用；失败也无妨，下次请求会再走一遍
        void refreshAccessToken().catch(() => {})
        if (error && typeof error === 'object' && !('userMessage' in error)) {
          const target = error as { userMessage?: string }
          target.userMessage = retryMessage
        }
        logger.warn(
          `[request] 401 non-idempotent ${method.toUpperCase()} ${originalRequest.url ?? ''}: ` +
            'session refreshed, request not replayed (avoid duplicate submit)'
        )
        return Promise.reject(error)
      }

      if (isRefreshing) {
        // 修复：为 pending 请求设置 _retry 标志，防止重试后再次 401 时触发重复刷新循环
        originalRequest._retry = true
        return new Promise((resolve, reject) => {
          // FH-01 修复：防御性超时，避免 refreshAccessToken 异常导致 pending 请求永久挂起
          const timer = setTimeout(() => {
            // 超时后从队列移除（若仍在队列中），避免 flush/reject 重复处理
            const idx = pendingRequests.findIndex((entry) => entry.timer === timer)
            if (idx >= 0) pendingRequests.splice(idx, 1)
            reject(new Error(t('errorPolicy.tokenRefreshTimeout')))
          }, DEFENSIVE_PENDING_TIMEOUT_MS)
          pendingRequests.push({ resolve, reject, request: originalRequest, timer })
        })
      }

      originalRequest._retry = true
      isRefreshing = true
      try {
        const newToken = await refreshAccessToken()
        if (newToken) {
          flushPendingRequests(newToken)
          originalRequest.headers.Authorization = `Bearer ${newToken}`
          return request(originalRequest)
        }
      } finally {
        isRefreshing = false
      }

      rejectPendingRequests(error)
      clearAuthState()
      redirectToLogin()
      return Promise.reject(error)
    }

    if (status === 401) {
      clearAuthState()
      redirectToLogin(detail || t('errorPolicy.loginExpired'))
      return Promise.reject(error)
    }

    // SEC-FIX (H1): 业务错误 (403/404/422/5xx/网络) 不再由拦截器弹全局提示。
    // 原实现拦截器与页面层 (showHttpFeedback/ElMessage(normalizeHttpError)) 各弹一次,
    // 用户看到两条重复消息。反馈责任统一收敛到页面层:
    // - 页面 action handler 用 showHttpFeedback / normalizeHttpError 弹上下文相关提示
    // - 页面列表加载用 pageError 内联展示
    // 拦截器仅记录日志便于排查 fire-and-forget 调用的静默失败。
    const url = originalRequest?.url ?? ''
    if (status === 403) {
      logger.warn(`[request] 403 forbidden: ${originalRequest?.method?.toUpperCase() ?? ''} ${url}`)
      return Promise.reject(error)
    }

    if (status === 404) {
      logger.warn(`[request] 404 not found: ${originalRequest?.method?.toUpperCase() ?? ''} ${url}`)
      return Promise.reject(error)
    }

    if (status === 422) {
      logger.warn(`[request] 422 validation failed: ${originalRequest?.method?.toUpperCase() ?? ''} ${url}`)
      return Promise.reject(error)
    }

    if (status >= 500) {
      logger.warn(`[request] ${status} server error: ${originalRequest?.method?.toUpperCase() ?? ''} ${url}`)
      return Promise.reject(error)
    }

    if (status === 0) {
      // P1-30 修复：ISS-106 引入了 getNetworkErrorMessage（超时/断网/连接拒绝
      // 的中文映射表），但**全仓没有任何生产调用点**——只有单测和一句注释
      // 提到它。结果是网络层错误仍把 axios 英文原文（"timeout of 60000ms
      // exceeded" / "Network Error"）透传给用户。
      // 此处把映射结果挂到 error.userMessage，由 normalizeHttpErrorInfo
      // 优先采用，页面层无需逐个调用即可拿到中文提示。
      const networkMessage = getNetworkErrorMessage(error)
      if (networkMessage && error && typeof error === 'object' && !('userMessage' in error)) {
        const target = error as { userMessage?: string }
        target.userMessage = networkMessage
      }
      logger.warn(`[request] network error (${networkMessage ?? 'unmapped'}): ${originalRequest?.method?.toUpperCase() ?? ''} ${url}`)
      return Promise.reject(error)
    }

    logger.warn(`[request] request failed: ${originalRequest?.method?.toUpperCase() ?? ''} ${url}`)
    return Promise.reject(error)
  }
)

// L-28 修复：GET 请求去重，相同 URL+params 的并发 GET 请求复用同一个 Promise
// 仅对 GET 请求去重；POST/PUT/DELETE 等可能有副作用，不做去重
const inflightRequests = new Map<string, Promise<unknown>>()

/**
 * R-004 修复：稳定序列化 GET 去重 key
 *
 * 原实现 `JSON.stringify(params, sortedKeys)` 仅对顶层 key 排序，存在以下歧义风险：
 *   - 嵌套对象 key 顺序不同但语义相同：`{a: {x: 1, y: 2}}` 与 `{a: {y: 2, x: 1}}`
 *     会生成不同字符串，导致语义相同的请求被重复发送。
 *   - 数组顺序语义重要：`{tags: ['a', 'b']}` 与 `{tags: ['b', 'a']}` 应生成不同字符串。
 *
 * 本函数递归排序对象 key，保留数组顺序，与 JSON.stringify 边界行为对齐
 * （对象中的 undefined 值跳过该 key，数组中的 undefined 视为 null）。
 */
function stableSerialize(value: unknown): string {
  if (value === null) return 'null'
  if (value === undefined) return 'null'
  if (typeof value !== 'object') {
    return JSON.stringify(value)
  }
  if (Array.isArray(value)) {
    // 数组保留元素顺序（语义重要），仅递归处理每个元素
    return `[${value.map(stableSerialize).join(',')}]`
  }
  if (value instanceof Date) {
    return JSON.stringify(value.toISOString())
  }
  // 普通对象：递归排序 key，与 JSON.stringify 一致跳过 undefined 值
  const obj = value as Record<string, unknown>
  const pairs = Object.keys(obj)
    .sort()
    .filter((key) => obj[key] !== undefined)
    .map((key) => `${JSON.stringify(key)}:${stableSerialize(obj[key])}`)
  return `{${pairs.join(',')}}`
}

function getRequestKey(config: InternalAxiosRequestConfig | Record<string, unknown>): string {
  const method = String(config?.method || 'get').toLowerCase()
  if (method === 'get') {
    // R-004 修复：使用 stableSerialize 递归排序 key，支持复杂参数（嵌套对象/数组）的稳定去重。
    // 原 M-FE-3 修复仅排序顶层 key，复杂参数场景仍有歧义风险。
    const params = config?.params ?? {}
    return `${method}:${config?.url}:${stableSerialize(params)}`
  }
  return ''
}

/**
 * P1-27 修复：GET 去重记录的清理。
 *
 * 原实现是 `promise.finally(() => inflightRequests.delete(key))`。
 * `finally` 会**派生出一个新 Promise** 并随源码 rejection —— 而这个派生
 * Promise 被丢弃、无人处理，真实浏览器里就是一次 unhandledrejection
 * （Sentry 噪音，且可能触发全局 onunhandledrejection 上报）。
 *
 * 改为 then(onFulfilled, onRejected) 显式接住两侧，再用一个空 catch 兜底：
 * 清理逻辑照旧执行，派生 Promise 转为 resolved；原始 promise 的 rejection
 * 仍由 return 给调用方的那一个承载，调用方的 catch 不受影响。
 *
 * 抽成独立函数是为了可测：jsdom 不派发 unhandledrejection 事件（实测
 * 故意不处理的拒绝也收不到），只能对这个函数本身做形状断言。
 */
export function clearInflightOnSettle(promise: Promise<unknown>, key: string): void {
  const cleanup = () => {
    inflightRequests.delete(key)
  }
  promise.then(cleanup, cleanup).catch(() => {})
}

// 包装 axios 实例的 request 方法以实现 GET 去重
// 拦截器（token 注入、401 刷新、错误提示）仍由原始 request 方法内部驱动
const originalRequestMethod = request.request.bind(request)
;(request as unknown as { request: (config: DedupeableRequestConfig) => Promise<unknown> }).request = function (config: DedupeableRequestConfig) {
  // _retry 请求（如 401 刷新后重试）跳过去重，确保重试真正执行，
  // 避免返回 inflight Promise 造成自引用导致永久挂起
  // H-FE-2 修复：bypassDedupe=true 时跳过去重，避免实时数据接口在 refresh 期间被阻塞
  const key = config?._retry || config?.bypassDedupe ? '' : getRequestKey(config || {})
  if (key) {
    const existing = inflightRequests.get(key)
    if (existing) {
      // 复用进行中的相同 GET 请求，避免重复发送
      return existing
    }
  }
  const promise = originalRequestMethod(config)
  if (key) {
    inflightRequests.set(key, promise)
    // 请求完成（成功或失败）后清除 inflight 记录，避免内存泄漏及后续相同请求被错误复用
    clearInflightOnSettle(promise, key)
  }
  return promise
}

/**
 * R-E1 完成：显式 GET 去重唯一入口。
 * 历史遗留的 DEDUPE_METHODS 快捷方法猴子补丁（BUG-006 兼容桥）已删除——
 * 全部 API 模块已迁移到本函数（或 request.request 直调），
 * 少量 request.delete() 调用回落 axios 原生快捷方法，DELETE 本就不参与去重，
 * 与"POST/PUT/PATCH 不去重"的设计哲学一致。
 */
export function dedupedGet<T = unknown>(url: string, config?: DedupeShortcutConfig): Promise<AxiosResponse<T>> {
  return request.request({ ...(config || {}), method: 'get', url }) as Promise<AxiosResponse<T>>
}

type DedupeShortcutConfig = AxiosRequestConfig & {
  _retry?: boolean
  bypassDedupe?: boolean
}

export async function requestData<T>(promise: Promise<AxiosResponse<unknown>>): Promise<T> {
  // W1-6: 入参放宽为 AxiosResponse<unknown>（配合 dedupedGet<T = unknown>，消除生产代码
  // 最后一处显式 any）；调用方不传 T 时由本函数内部收窄，不再依赖 any 的双向可赋值。
  const res = await promise
  return (res.data as ApiResponse<T>).data
}

export async function requestPageData<T>(promise: Promise<AxiosResponse<unknown>>): Promise<UnifiedPageResult<T>> {
  const res = await promise
  const body = res.data as ApiResponse<unknown>
  return normalizePageResult<T>(body.data)
}

export default request
