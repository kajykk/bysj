import { describe, expect, it } from 'vitest'
import { resolveGuardResult, resolveRoleHome } from './guard'
import { ROUTE_PERMISSIONS } from '@/config/routeAccess'

describe('resolveRoleHome', () => {
  it('returns admin home for admin role', () => {
    expect(resolveRoleHome('admin')).toBe('/admin/dashboard')
  })

  it('returns admin home for super_admin role', () => {
    expect(resolveRoleHome('super_admin')).toBe('/admin/dashboard')
  })

  it('returns counselor home for counselor role', () => {
    expect(resolveRoleHome('counselor')).toBe('/counselor/dashboard')
  })

  it('returns /403 for unknown roles', () => {
    // L-FE-6 修复：未知角色不默认跳转用户首页，返回 /403 拒绝访问
    expect(resolveRoleHome('guest')).toBe('/403')
  })
})

describe('resolveGuardResult', () => {
  it('allows anonymous access to login and reset password', () => {
    expect(resolveGuardResult('/login', {}, { isLoggedIn: false, role: '' })).toBe(true)
    expect(resolveGuardResult('/reset-password', {}, { isLoggedIn: false, role: '' })).toBe(true)
  })

  it('redirects logged-in users away from login page', () => {
    // M26 修复（ROUND_23）：roleVerified 表示角色来自已验证来源（token claims
    // 与内存角色一致）。已登录且已验证才按角色跳转。
    expect(
      resolveGuardResult('/login', {}, { isLoggedIn: true, role: 'user', roleVerified: true })
    ).toBe('/user/dashboard')
  })

  it('redirects unauthenticated users to login', () => {
    expect(resolveGuardResult('/user/dashboard', { role: 'user' }, { isLoggedIn: false, role: '' })).toBe('/login')
  })

  it('redirects mismatched roles to forbidden page', () => {
    expect(
      resolveGuardResult(
        '/admin/dashboard',
        { role: 'admin' },
        { isLoggedIn: true, role: 'user', roleVerified: true }
      )
    ).toBe('/forbidden')
  })

  it('allows valid authorized access', () => {
    expect(
      resolveGuardResult(
        '/user/warnings',
        { role: 'user', permissions: [...ROUTE_PERMISSIONS.userWarnings] },
        { isLoggedIn: true, role: 'user' }
      )
    ).toBe(true)
  })

  // ===== M26 修复（ROUND_23）：角色必须来自已验证来源，localStorage 占位值不能单独放行管理端 =====

  it('篡改 localStorage 为 super_admin 且无有效凭证 ⇒ 不放行 /admin/*', () => {
    // 场景：DevTools 改 localStorage.user.role='super_admin' 并刷新。
    // 内存角色确实是 super_admin，但 token claims 对不上 ⇒ roleVerified=false。
    expect(
      resolveGuardResult(
        '/admin/dashboard',
        { role: 'admin' },
        { isLoggedIn: true, role: 'super_admin', roleVerified: false }
      )
    ).toBe('/login')
    // 连 super_admin 自己的 meta 也不放行
    expect(
      resolveGuardResult(
        '/admin/users',
        { role: ['admin', 'super_admin'] },
        { isLoggedIn: true, role: 'super_admin', roleVerified: false }
      )
    ).toBe('/login')
  })

  it('未验证角色时不按占位 role 做跳转决策（/login 停在当前页）', () => {
    expect(
      resolveGuardResult('/login', {}, { isLoggedIn: true, role: 'super_admin', roleVerified: false })
    ).toBe(true)
    expect(
      resolveGuardResult(
        '/reset-password',
        {},
        { isLoggedIn: true, role: 'admin', roleVerified: false }
      )
    ).toBe(true)
  })

  it('不传 roleVerified 时按未验证处理（fail-closed，调用方漏传也不放行）', () => {
    expect(
      resolveGuardResult('/admin/dashboard', { role: 'admin' }, { isLoggedIn: true, role: 'admin' })
    ).toBe('/login')
  })

  it('已验证角色放行管理端（正常管理员链路不受影响）', () => {
    expect(
      resolveGuardResult(
        '/admin/dashboard',
        { role: 'admin' },
        { isLoggedIn: true, role: 'admin', roleVerified: true }
      )
    ).toBe(true)
    expect(
      resolveGuardResult(
        '/admin/dashboard',
        { role: ['admin', 'super_admin'] },
        { isLoggedIn: true, role: 'super_admin', roleVerified: true }
      )
    ).toBe(true)
  })

  it('R04: /admin/model-training 属于管理端，未验证角色回登录页', () => {
    // 原 /user/model-training 是用户区多角色路由（不按管理端口径约束）；
    // R04 收紧为管理员路由后，未验证的 admin 占位值不再能进入内部 ML 页面。
    expect(
      resolveGuardResult(
        '/admin/model-training',
        { role: ['admin', 'super_admin'] },
        { isLoggedIn: true, role: 'admin', roleVerified: false }
      )
    ).toBe('/login')
    // 旧 URL 作为别名同样按管理端 meta 判定
    expect(
      resolveGuardResult(
        '/user/model-training',
        { role: ['admin', 'super_admin'] },
        { isLoggedIn: true, role: 'admin', roleVerified: false }
      )
    ).toBe('/login')
  })

  it('R04: 学生访问模型训练路由被拒（旧 URL 与管理员 URL 均 /forbidden）', () => {
    for (const path of ['/admin/model-training', '/user/model-training']) {
      expect(
        resolveGuardResult(
          path,
          { role: ['admin', 'super_admin'] },
          { isLoggedIn: true, role: 'user', roleVerified: true }
        )
      ).toBe('/forbidden')
    }
  })

  it('allows array roles when any matches (SEC-FIX H5)', () => {
    // 数组 role 语义以仍保留的多角色路由（复核任务：counselor/admin/super_admin）验证
    const meta = { role: ['counselor', 'admin', 'super_admin'] }
    expect(
      resolveGuardResult('/counselor/reviews', meta, { isLoggedIn: true, role: 'counselor', roleVerified: true })
    ).toBe(true)
    expect(
      resolveGuardResult('/counselor/reviews', meta, { isLoggedIn: true, role: 'admin', roleVerified: true })
    ).toBe(true)
    expect(
      resolveGuardResult('/counselor/reviews', meta, { isLoggedIn: true, role: 'super_admin', roleVerified: true })
    ).toBe(true)
    // 不在白名单 -> forbidden
    expect(
      resolveGuardResult('/counselor/reviews', meta, { isLoggedIn: true, role: 'user', roleVerified: true })
    ).toBe('/forbidden')
  })
})

describe('强制改密引导', () => {
  const forced = { isLoggedIn: true, role: 'user', roleVerified: true, mustChangePassword: true }

  it('必须改密用户只能访问改密页，手动输入业务 URL 会被送回', () => {
    expect(resolveGuardResult('/change-password', {}, forced)).toBe(true)
    for (const path of ['/user/dashboard', '/admin/accounts', '/counselor/users', '/']) {
      expect(resolveGuardResult(path, {}, forced)).toBe('/change-password')
    }
  })

  it('普通用户访问改密页会回到角色首页；未登录访问改密页去登录', () => {
    expect(
      resolveGuardResult('/change-password', {}, { isLoggedIn: true, role: 'counselor', roleVerified: true })
    ).toBe('/counselor/dashboard')
    expect(resolveGuardResult('/change-password', {}, { isLoggedIn: false, role: '' })).toBe('/login')
  })
})

describe('根路径 `/` 重定向（空白壳修复）', () => {
  // `/` 只挂 MainLayout + children，路由表里没有 index 子路由。
  // 修复前 guard 直接放行 ⇒ MainLayout 渲染、内容区空白（登录后 redirect 回 `/` 必现）。
  it('已验证角色访问 `/` ⇒ 改跳各自角色首页', () => {
    expect(
      resolveGuardResult('/', {}, { isLoggedIn: true, role: 'admin', roleVerified: true })
    ).toBe('/admin/dashboard')
    expect(
      resolveGuardResult('/', {}, { isLoggedIn: true, role: 'counselor', roleVerified: true })
    ).toBe('/counselor/dashboard')
    expect(
      resolveGuardResult('/', {}, { isLoggedIn: true, role: 'user', roleVerified: true })
    ).toBe('/user/dashboard')
  })

  it('角色未验证访问 `/` ⇒ 回登录页重走凭证校验，不按占位值决策', () => {
    expect(
      resolveGuardResult('/', {}, { isLoggedIn: true, role: 'super_admin', roleVerified: false })
    ).toBe('/login')
    // 调用方漏传 roleVerified 也按未验证处理（fail-closed）
    expect(
      resolveGuardResult('/', {}, { isLoggedIn: true, role: 'admin' })
    ).toBe('/login')
  })

  it('未登录访问 `/` ⇒ 登录页（与其它受保护路由一致）', () => {
    expect(resolveGuardResult('/', {}, { isLoggedIn: false, role: '' })).toBe('/login')
  })

  it('非根路径不受影响（回归保护：重定向只对 `/` 精确匹配）', () => {
    expect(
      resolveGuardResult('/admin/dashboard', { role: 'admin' }, { isLoggedIn: true, role: 'admin', roleVerified: true })
    ).toBe(true)
    expect(resolveGuardResult('/adminx', {}, { isLoggedIn: true, role: 'admin', roleVerified: true })).toBe(true)
  })
})

describe('Phase 4 P1 管理端新路由权限（内容治理 / 运营看板）', () => {
  const ROUTES = ['/admin/content-governance', '/admin/ops-dashboard']
  const ADMIN_META = { role: ['admin', 'super_admin'] }

  it('admin 与 super_admin 可访问两个管理端路由', () => {
    for (const path of ROUTES) {
      expect(
        resolveGuardResult(path, ADMIN_META, { isLoggedIn: true, role: 'admin', roleVerified: true })
      ).toBe(true)
      expect(
        resolveGuardResult(path, ADMIN_META, { isLoggedIn: true, role: 'super_admin', roleVerified: true })
      ).toBe(true)
    }
  })

  it('咨询师与学生直接访问两个路由 ⇒ /forbidden', () => {
    for (const path of ROUTES) {
      for (const role of ['counselor', 'user']) {
        expect(
          resolveGuardResult(path, ADMIN_META, { isLoggedIn: true, role, roleVerified: true }),
          `${role} 访问 ${path}`
        ).toBe('/forbidden')
      }
    }
  })

  it('未登录访问两个路由 ⇒ /login', () => {
    for (const path of ROUTES) {
      expect(resolveGuardResult(path, ADMIN_META, { isLoggedIn: false, role: '' })).toBe('/login')
    }
  })

  it('角色未验证的 admin 不能进入两个路由 ⇒ /login（fail-closed）', () => {
    for (const path of ROUTES) {
      expect(
        resolveGuardResult(path, ADMIN_META, { isLoggedIn: true, role: 'admin', roleVerified: false })
      ).toBe('/login')
    }
  })
})
