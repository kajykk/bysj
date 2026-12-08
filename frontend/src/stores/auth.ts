import { computed, onScopeDispose, ref } from 'vue'
import { defineStore } from 'pinia'
import { authApi } from '@/api/auth'
import type { UserInfo } from '@/types/auth'
import { refreshAccessToken } from '@/api/request'
import {
  clearStoredAuth,
  getStoredRefreshToken,
  getStoredToken,
  getStoredUser,
  parseJwtRole,
  setStoredAuth,
} from '@/utils/authStorage'
import { clearSensitiveLocalStorage } from '@/utils/sensitiveStorage'
import { AUTH_SYNC_EVENT, broadcastAuthSync } from '@/utils/authBroadcast'

interface AuthSyncDetail {
  token?: string
  refreshToken?: string
  user?: UserInfo | null
}

export const useAuthStore = defineStore('auth', () => {
  const token = ref<string>(getStoredToken())
  const refreshToken = ref<string>(getStoredRefreshToken())
  const user = ref<UserInfo | null>(getStoredUser())

  const isLoggedIn = computed(() => !!token.value)
  const role = computed(() => user.value?.role || '')
  const mustChangePassword = computed(() => user.value?.must_change_password === true)

  function setMustChangePassword(value: boolean) {
    if (!user.value) return
    persistAuth({ user: { ...user.value, must_change_password: value } })
  }

  function mergeProfile(profile: UserInfo) {
    if (!user.value) return
    // 保留 token 中的已验证角色；profile 的角色只作为服务端资料同步，
    // 不能用可能过期的响应覆盖本地会话的角色校验来源。
    const nextUser = {
      ...user.value,
      nickname: profile.nickname,
      email: profile.email,
      must_change_password: profile.must_change_password ?? false,
    }
    persistAuth({ user: nextUser })
  }

  /**
   * M26 修复（ROUND_23）：内存里的 `role` 是否与后端签发的 token claims 一致。
   *
   * `user` 来自 localStorage（DevTools 可改），只有与 access_token 的 JWT
   * `role` claim 比对一致才认为「已验证」——token 由后端签名，改 payload 会
   * 让后端直接拒绝请求，因此这条比对是前端能拿到的最强凭证。
   * 不一致 / 解析不出 / 缺 token ⇒ false，路由守卫据此 fail-closed
   * （见 router/guard.ts 的 isAdminArea 判定与 /login 分支）。
   */
  const isRoleVerified = computed(() => {
    const claimRole = token.value ? parseJwtRole(token.value) : null
    return claimRole !== null && claimRole === role.value
  })

  function syncAuth(next: AuthSyncDetail) {
    if (next.token !== undefined) token.value = next.token
    if (next.refreshToken !== undefined) refreshToken.value = next.refreshToken
    if (next.user !== undefined) user.value = next.user
  }

  function persistAuth(next: AuthSyncDetail) {
    setStoredAuth(next)
    syncAuth(next)
    // M-18：登录/注册后必须真正广播，否则其它标签页的 tokenChannel 收不到消息
    broadcastAuthSync(next)
  }

  function installAuthSyncListener() {
    if (typeof window === 'undefined') return
    // 同标签页内同步：使用 CustomEvent 广播 auth 变更
    const handler = (event: Event) => {
      const customEvent = event as CustomEvent<AuthSyncDetail>
      if (customEvent.detail) syncAuth(customEvent.detail)
    }
    window.addEventListener(AUTH_SYNC_EVENT, handler)

    // ISS-008 修复：跨标签页 token 同步改用 BroadcastChannel
    // （sessionStorage 不触发 storage 事件，无法跨标签页同步 token）
    let tokenChannel: BroadcastChannel | null = null
    if (typeof BroadcastChannel !== 'undefined') {
      tokenChannel = new BroadcastChannel('auth_token_sync')
      tokenChannel.onmessage = (event: MessageEvent<string>) => {
        const newToken = event.data
        if (newToken) {
          token.value = newToken
        } else {
          token.value = ''
          refreshToken.value = ''
          user.value = null
        }
      }
    }

    // H-16 修复：跨标签页 user 同步 - 监听 storage 事件（user 仍在 localStorage）
    // 注意：storage 事件只在其他标签页触发，不会在修改数据的标签页本身触发
    const AUTH_STORAGE_KEYS = new Set(['user', 'token', 'token_expiry', 'refreshToken'])
    const storageHandler = (event: StorageEvent) => {
      // event.key === null 表示 localStorage 被清空（其他标签页调用 clear()）
      if (event.key === null) {
        syncAuth({ token: '', refreshToken: '', user: null })
        return
      }
      // 仅处理 auth 相关的 key 变更
      if (!AUTH_STORAGE_KEYS.has(event.key)) return
      // ISS-008: token 从 sessionStorage 读取（localStorage 中 token 已清理）
      // user 从 localStorage 读取
      if (event.key === 'user') {
        user.value = getStoredUser()
        // 如果 user 变为 null（其他标签页登出），也清除 token
        if (!user.value) {
          token.value = ''
          refreshToken.value = ''
        }
      }
    }
    window.addEventListener('storage', storageHandler)

    onScopeDispose(() => {
      window.removeEventListener(AUTH_SYNC_EVENT, handler)
      window.removeEventListener('storage', storageHandler)
      tokenChannel?.close()
    })
  }

  async function login(username: string, password: string) {
    const data = await authApi.login({ username, password })
    // 安全修复：refresh_token 由后端 HttpOnly Cookie 管理，前端不存储也不保留在内存
    persistAuth({ token: data.access_token, user: data.user })
    // SEC-FIX (H4): 登录成功后清理上一位用户残留的敏感 localStorage 数据
    clearSensitiveLocalStorage()
    return data
  }

  async function register(payload: {
    username: string
    email: string
    password: string
    role: 'user' | 'counselor'
    nickname?: string
  }): Promise<void> {
    await authApi.register(payload)
  }

  function restore(): void {
    token.value = getStoredToken()
    refreshToken.value = getStoredRefreshToken()
    user.value = getStoredUser()
    // 安全修复：refresh_token 已由后端 HttpOnly Cookie 管理，前端不再存储
    // 因此仅校验 access_token 和 user 是否存在
    if (!token.value || !user.value) {
      clearStoredAuth()
      token.value = ''
      refreshToken.value = ''
      user.value = null
    }
  }

  async function refreshSession(): Promise<boolean> {
    const newToken = await refreshAccessToken()
    if (!newToken) {
      await logout()
      return false
    }
    token.value = newToken
    broadcastAuthSync({ token: newToken })
    return true
  }

  async function logout(): Promise<void> {
    const currentRefreshToken = refreshToken.value
    try {
      await authApi.logout(currentRefreshToken ? { refresh_token: currentRefreshToken } : {})
    } finally {
      clearStoredAuth()
      token.value = ''
      refreshToken.value = ''
      user.value = null
      // M-18：登出也要广播空 token，否则其它标签页仍持有旧 access token
      broadcastAuthSync({ token: '', refreshToken: '', user: null })
      // SEC-FIX (C3): 清除会话级内存状态，防止 A 用户的任务进度/分析同意状态泄漏给 B 用户
      try {
        const { resetTaskProgress } = await import('@/composables/useTaskProgress')
        resetTaskProgress()
        const { resetAnalyticsConsent } = await import('@/composables/useAnalytics')
        resetAnalyticsConsent()
      } catch {
        // 模块动态加载失败时静默降级（状态已由下一次登录前的 restore 流程兜底）
      }
      // SEC-FIX (H4): 清除 localStorage 中的敏感健康数据 (日记预览/生理记录/评估历史)
      clearSensitiveLocalStorage()
    }
  }

  installAuthSyncListener()

  const username = computed(() => user.value?.username || '')

  return { token, refreshToken, user, isLoggedIn, role, mustChangePassword, isRoleVerified, username, login, register, restore, refreshSession, logout, persistAuth, setMustChangePassword, mergeProfile, broadcastAuthSync }
})
