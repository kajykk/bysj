/**
 * R14 审计脚本共用的本地静态服务器与桩数据。
 *
 * 被以下脚本复用：
 *   - scripts/lighthouse-baseline.mjs       Lighthouse 分数基线
 *   - scripts/mobile-layout-audit.mjs        375×667 / 390×844 布局与交互检查
 *
 * 设计要点（与 scripts/csp-probe.mjs 的既有约定保持一致）：
 *   1. 静态服务器必须做 SPA 回退，否则前端路由 404，审计结果全部失真。
 *   2. 登录态通过同源外链 /__r14-bootstrap.js 在应用脚本前写入：前端把
 *      access_token 存在 sessionStorage（按标签页隔离），Lighthouse 新开标签页
 *      拿不到，只能由页面自身在首屏写入。生产产物 dist 不被修改。
 *   3. API 桩数据按后端 schema 形状返回，让表格/图表真正渲染。
 */
import http from 'node:http'
import fs from 'node:fs'
import path from 'node:path'

export const AUDIT_ROUTES = [
  { name: 'user-dashboard', route: '/user/dashboard', role: 'user', desc: '学生端 仪表盘' },
  { name: 'user-risk', route: '/user/risk', role: 'user', desc: '学生端 多模态风险评估' },
  { name: 'user-assessments', route: '/user/assessments', role: 'user', desc: '学生端 评估历史' },
  { name: 'user-reports', route: '/user/reports', role: 'user', desc: '学生端 报告中心（含导出）' },
  { name: 'counselor-dashboard', route: '/counselor/dashboard', role: 'counselor', desc: '咨询师端 仪表盘' },
  { name: 'counselor-reviews', route: '/counselor/reviews', role: 'counselor', desc: '咨询师端 复核任务' },
  { name: 'admin-dashboard', route: '/admin/dashboard', role: 'super_admin', desc: '管理端 仪表盘' },
  { name: 'admin-reports', route: '/admin/reports', role: 'super_admin', desc: '管理端 批量报告（含异步导出）' },
  { name: 'admin-model-training', route: '/admin/model-training', role: 'super_admin', desc: 'M1 模型训练控制台' },
  { name: 'admin-content-governance', route: '/admin/content-governance', role: 'super_admin', desc: 'M1 内容治理' },
  { name: 'admin-ops-dashboard', route: '/admin/ops-dashboard', role: 'super_admin', desc: 'M1 运营看板' },
]

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.webmanifest': 'application/manifest+json',
  '.txt': 'text/plain; charset=utf-8',
  '.map': 'application/json; charset=utf-8',
}

/** 登录态种子。payload.role 必须与 user.role 一致，否则守卫 fail-closed 回登录页。 */
export function bootstrapScript(role) {
  return `
try {
  var b64 = function (o) {
    return btoa(JSON.stringify(o)).replace(/=/g, '').replace(/\\+/g, '-').replace(/\\//g, '_');
  };
  var token = b64({ alg: 'HS256', typ: 'JWT' }) + '.' +
    b64({ sub: '1', role: '${role}', exp: Math.floor(Date.now() / 1000) + 86400 }) + '.sig';
  sessionStorage.setItem('token', token);
  sessionStorage.setItem('token_expiry', String(Date.now() + 86400000));
  localStorage.setItem('user', JSON.stringify({
    id: 1, username: 'r14_${role}', nickname: 'R14', role: '${role}', must_change_password: false
  }));
  localStorage.setItem('dws:onboarding:completed:${role}:v1', 'true');
} catch (e) {}
`
}

const ok = (data) => ({ code: 0, message: 'ok', data })

const PENDING_ITEMS = [
  { id: 101, title: '考前焦虑的自我调节指南', content_type: 'article', category: 'stress', status: 'published', created_at: '2026-06-01T08:00:00', needs_review_reason: 'overdue_for_review', days_since_creation: 200 },
  { id: 102, title: '睡眠卫生与情绪稳定', content_type: 'video', category: 'sleep', status: 'draft', created_at: '2026-12-01T09:30:00', needs_review_reason: 'pending_review', days_since_creation: 17 },
  { id: 103, title: null, content_type: 'article', category: 'peer', status: 'takedown', created_at: '2026-11-11T12:00:00', needs_review_reason: 'pending_review', days_since_creation: 37 },
]

const CONTENT_HISTORY = {
  content_id: 101,
  history: [
    { id: 9001, action: 'content.review', operator_id: 2, operator_role: 'admin', detail: '{"note":"通过复审"}', created_at: '2026-12-10T10:00:00' },
    { id: 9002, action: 'content.takedown', operator_id: 2, operator_role: 'admin', detail: '{"reason":"内容过期"}', created_at: '2026-12-11T10:00:00' },
  ],
  total_events: 2,
}

/** 按端点返回与后端 schema 对齐的桩数据；未知端点返回空列表信封，避免页面卡在 loading。 */
export function stubFor(url) {
  const u = url.split('?')[0]
  if (u.endsWith('/admin/stats')) {
    return ok({
      total_users: 1280, total_counselors: 24, today_warnings: 6, today_unhandled_warnings: 2,
      total_assessments: 8421, high_risk_users: 37, total_templates: 18, active_templates: 12,
      yesterday_users: 1264, yesterday_warnings: 9, yesterday_assessments: 131, yesterday_templates: 18,
    })
  }
  if (u.endsWith('/ops-dashboard/overview')) {
    return ok({
      generated_at: '2026-12-18T02:00:00',
      review: { status_distribution: { pending: 12, in_review: 4, resolved: 88 }, total_pending: 16, crisis_pending: 2, recent_7d_count: 55, avg_response_hours_7d: 6.4, sla_target_hours: 24, sla_met: true },
      crisis: { count_24h: 3, count_7d: 11, status_distribution_7d: { detected: 5, reviewed: 4, escalated: 2 } },
      feedback: { count_7d: 42, agreement_rate_7d: 0.81 },
      kill_switch: { paused: false, source: 'redis' },
      audit_events: [],
      content: { total: 156, status_distribution: { published: 120, draft: 24, takedown: 12 }, type_distribution: { article: 96, video: 60 } },
    })
  }
  if (u.endsWith('/ops-dashboard/review-metrics')) {
    return ok({
      period_days: 7,
      since: '2026-12-11T00:00:00',
      status_distribution: { pending: 12, in_review: 4, resolved: 88 },
      total_pending: 16, crisis_pending: 2, recent_7d_count: 55, avg_response_hours_7d: 6.4,
      sla_target_hours: 24, sla_met: true,
    })
  }
  if (u.endsWith('/content-governance/pending')) {
    return ok({ items: PENDING_ITEMS, total: PENDING_ITEMS.length, page: 1, page_size: 10, review_cycle_days: 90 })
  }
  if (u.includes('/content-governance/history/')) return ok(CONTENT_HISTORY)
  if (u.endsWith('/model/status')) {
    return ok({
      model_dir: '/app/models/artifacts',
      ready: true,
      items: [
        { model_id: 'structured_logistic_regression_quick', exists: true, path: 'structured_logistic_regression_quick.joblib' },
        { model_id: 'text_depression_model', exists: true, path: 'text_depression_model' },
        { model_id: 'text_depression_tfidf', exists: true, path: 'text_depression_tfidf.joblib' },
      ],
    })
  }
  if (u.endsWith('/model/training/jobs')) return ok({ jobs: [] })
  if (u.endsWith('/reports/templates')) {
    return ok({ templates: [{ id: 1, name: '用户风险报告', description: '近 90 天风险趋势', type: 'pdf' }], total: 1 })
  }
  if (u.endsWith('/reports/pdf/jobs')) {
    return ok({ jobs: [{ job_id: 'job-20261218-001', status: 'completed', created_at: '2026-12-18T01:00:00' }], total: 1 })
  }
  if (u.endsWith('/reports/excel/jobs')) return ok({ jobs: [], total: 0 })
  if (u.endsWith('/reports/batch-export/excel/async')) {
    return ok({ job_id: 'excel-r14-001', status: 'queued' })
  }
  if (/\/reports\/excel\/[^/]+\/status$/.test(u)) {
    return ok({
      id: 'excel-r14-001',
      job_id: 'excel-r14-001',
      status: 'running',
      progress: 42,
      filename: 'batch-export.xlsx',
      created_at: '2026-12-18T02:05:00',
    })
  }
  if (u.endsWith('/user/risk/trend')) {
    return ok({
      days: 30, direction: 'up',
      points: [
        { date: '2026-11-20', risk_score: 42, risk_level: 2 },
        { date: '2026-11-27', risk_score: 48, risk_level: 2 },
        { date: '2026-12-04', risk_score: 55, risk_level: 3 },
        { date: '2026-12-11', risk_score: 61, risk_level: 3 },
      ],
    })
  }
  if (u.endsWith('/user/risk/report')) {
    return ok({
      risk_score: 61.2, risk_level: 3, trend: 'up', severity: 'high',
      main_factors: [
        { feature: 'sleep_quality', importance: 0.42, direction: 'positive' },
        { feature: 'social_activity', importance: 0.28, direction: 'positive' },
      ],
      recommendations: ['保持规律作息', '预约咨询师访谈'],
      generated_at: '2026-12-18T00:00:00',
    })
  }
  if (u.endsWith('/user/data/history')) {
    return ok({ items: [{ id: 11, type: 'structured', created_at: '2026-12-01T08:30:00', data: { scale: 'PHQ-9', severity: 'high', risk_score: 72.5 } }], total: 1, page: 1, page_size: 10 })
  }
  if (u.endsWith('/monitoring/frontend-metrics')) return ok({ accepted: true })
  return ok({ items: [], total: 0, page: 1, page_size: 10 })
}

/**
 * 启动审计用静态服务器。
 * @param {{distDir: string}} options
 * @returns {Promise<{baseUrl: string, setRole: (role: string) => void, close: () => void}>}
 */
export async function startAuditServer({ distDir }) {
  let role = 'user'
  const server = http.createServer((req, res) => {
    const rawUrl = req.url || '/'
    const urlPath = decodeURIComponent(rawUrl.split('?')[0])

    if (urlPath === '/__r14-bootstrap.js') {
      res.writeHead(200, { 'Content-Type': 'text/javascript; charset=utf-8' })
      res.end(bootstrapScript(role))
      return
    }
    if (urlPath.startsWith('/api/')) {
      res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' })
      res.end(JSON.stringify(stubFor(urlPath)))
      return
    }

    let filePath = path.join(distDir, urlPath === '/' ? '/index.html' : urlPath)
    if (!fs.existsSync(filePath) && !path.extname(urlPath)) filePath = path.join(distDir, 'index.html')
    if (!filePath.startsWith(distDir) || !fs.existsSync(filePath)) {
      res.writeHead(404)
      res.end('not found')
      return
    }
    let body = fs.readFileSync(filePath)
    if (filePath.endsWith('index.html')) {
      // 同源外链脚本：避免内联脚本触发 CSP script-src 'self'
      body = Buffer.from(
        body.toString().replace('<head>', '<head>\n<script src="/__r14-bootstrap.js"></script>')
      )
    }
    res.writeHead(200, { 'Content-Type': MIME[path.extname(filePath).toLowerCase()] || 'application/octet-stream' })
    res.end(body)
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  return {
    baseUrl: `http://127.0.0.1:${server.address().port}`,
    setRole: (nextRole) => {
      role = nextRole
    },
    close: () => server.close(),
  }
}
