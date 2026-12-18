#!/usr/bin/env node
/**
 * R14 无障碍与移动端验证：Lighthouse 基线采集脚本（可复现）。
 *
 * 为什么不直接 `npx lighthouse http://localhost:5173`：
 *   1. 三端主链路与 M1 新增页面都要求登录态。前端把 access_token 放在
 *      sessionStorage（按标签页隔离），Lighthouse 自己新开的标签页拿不到，
 *      会一律跳 /login —— 那样的分数测的是登录页，不是目标页。
 *      因此脚本通过 scripts/lib/audit-harness.mjs 注入同源引导脚本，在应用
 *      脚本执行前写入合法 JWT（payload 含 role）与 user 白名单字段。
 *      dist 产物本身不被修改。
 *   2. 本环境无后端。所有 /api 请求由脚本按端点返回与 schema 对齐的桩数据，
 *      让图表/表格/看板真正渲染出内容（空内容会让对比度、标签类审计失真）。
 *   3. 需要固定视口，见 VIEWPORTS。
 *
 * 用法：
 *   npm run build
 *   node scripts/lighthouse-baseline.mjs                 # 全部路由 × 2 视口 × 1 次
 *   node scripts/lighthouse-baseline.mjs --runs=3        # 每档重复 3 次，取中位数
 *   node scripts/lighthouse-baseline.mjs --only=/admin/ops-dashboard
 *   node scripts/lighthouse-baseline.mjs --output-dir=./lighthouse-baseline
 *
 * 输出：<output-dir>/lighthouse-baseline-<yyyymmdd>.json（汇总）
 *      <output-dir>/raw/*.json（Lighthouse 原始报告，便于逐条复核）
 *
 * 依赖：frontend devDependencies 的 lighthouse + chrome-launcher；系统需有 Chrome。
 * 无 Chrome 时以退出码 2 明确报错，不产出任何分数。
 */
import fs from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import lighthouse from 'lighthouse'
import * as chromeLauncher from 'chrome-launcher'
import { AUDIT_ROUTES, startAuditServer } from './lib/audit-harness.mjs'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const DIST = path.join(__dirname, '..', 'dist')

const argv = process.argv.slice(2)
const argValue = (name, fallback) => {
  const hit = argv.find((a) => a.startsWith(`--${name}=`))
  return hit ? hit.split('=').slice(1).join('=') : fallback
}
const RUNS = Number(argValue('runs', '1'))
const ONLY = argValue('only', '')
const OUTPUT_DIR = path.resolve(__dirname, '..', argValue('output-dir', 'lighthouse-baseline'))

const ROUTES = AUDIT_ROUTES.filter((r) => !ONLY || r.route === ONLY)

const VIEWPORTS = [
  {
    key: 'mobile-375x667',
    formFactor: 'mobile',
    screenEmulation: { mobile: true, width: 375, height: 667, deviceScaleFactor: 2, disabled: false },
    throttling: {
      rttMs: 150,
      throughputKbps: 1638.4,
      cpuSlowdownMultiplier: 4,
      requestLatencyMs: 562.5,
      downloadThroughputKbps: 1474.56,
      uploadThroughputKbps: 675,
    },
    throttlingMethod: 'simulate',
  },
  {
    key: 'desktop-1350x940',
    formFactor: 'desktop',
    screenEmulation: { mobile: false, width: 1350, height: 940, deviceScaleFactor: 1, disabled: false },
    throttling: {
      rttMs: 40,
      throughputKbps: 10_240,
      cpuSlowdownMultiplier: 1,
      requestLatencyMs: 0,
      downloadThroughputKbps: 0,
      uploadThroughputKbps: 0,
    },
    throttlingMethod: 'simulate',
  },
]

const median = (values) => {
  const sorted = [...values].sort((a, b) => a - b)
  const mid = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2
}

async function runAudit({ port, url, viewport }) {
  const config = {
    extends: 'lighthouse:default',
    settings: {
      onlyCategories: ['performance', 'accessibility', 'best-practices', 'seo'],
      formFactor: viewport.formFactor,
      screenEmulation: viewport.screenEmulation,
      throttling: viewport.throttling,
      throttlingMethod: viewport.throttlingMethod,
    },
  }
  const result = await lighthouse(url, { port, output: 'json', logLevel: 'error', quiet: true }, config)
  if (!result || !result.lhr) throw new Error(`Lighthouse 未返回结果：${url}`)
  return result.lhr
}

async function main() {
  if (!fs.existsSync(path.join(DIST, 'index.html'))) {
    console.error('未找到 dist/index.html，请先执行 `npm run build`。')
    process.exit(2)
  }
  let chrome
  try {
    chrome = await chromeLauncher.launch({
      chromeFlags: ['--headless=new', '--no-sandbox', '--disable-setuid-sandbox', '--disable-dev-shm-usage'],
    })
  } catch (error) {
    console.error('无法启动 Chrome，Lighthouse 基线未执行。可复现命令：')
    console.error('  npm run build && node scripts/lighthouse-baseline.mjs')
    console.error(String(error))
    process.exit(2)
  }

  const server = await startAuditServer({ distDir: DIST })
  const dateTag = new Date().toISOString().slice(0, 10).replace(/-/g, '')
  const rawDir = path.join(OUTPUT_DIR, 'raw')
  fs.mkdirSync(rawDir, { recursive: true })

  const rows = []
  try {
    for (const viewport of VIEWPORTS) {
      for (const target of ROUTES) {
        server.setRole(target.role)
        const scores = { performance: [], accessibility: [], 'best-practices': [], seo: [] }
        const failedA11y = new Map()
        for (let run = 1; run <= RUNS; run += 1) {
          server.setRole(target.role)
          const lhr = await runAudit({ port: chrome.port, url: `${server.baseUrl}${target.route}`, viewport })
          for (const key of Object.keys(scores)) scores[key].push(lhr.categories[key]?.score ?? 0)
          for (const ref of lhr.categories.accessibility?.auditRefs || []) {
            const audit = lhr.audits[ref.id]
            if (audit && audit.score !== null && audit.score < 1) {
              const prev = failedA11y.get(ref.id) || { id: ref.id, title: audit.title, count: 0, items: [] }
              prev.count += (audit.details?.items || []).length || 1
              if (prev.items.length === 0 && audit.details?.items) {
                prev.items = audit.details.items.slice(0, 5).map((item) => ({
                  selector: item.node?.selector || item.node?.snippet?.slice(0, 120) || '',
                  explanation: item.node?.explanation || '',
                }))
              }
              failedA11y.set(ref.id, prev)
            }
          }
          fs.writeFileSync(
            path.join(rawDir, `${target.name}__${viewport.key}__run${run}.json`),
            JSON.stringify(lhr),
          )
        }
        const row = {
          route: target.route,
          name: target.name,
          desc: target.desc,
          viewport: viewport.key,
          viewportSize: `${viewport.screenEmulation.width}x${viewport.screenEmulation.height}`,
          formFactor: viewport.formFactor,
          runs: RUNS,
          performance: median(scores.performance),
          accessibility: median(scores.accessibility),
          bestPractices: median(scores['best-practices']),
          seo: median(scores.seo),
          failedA11y: [...failedA11y.values()],
        }
        rows.push(row)
        console.log(
          `${viewport.key.padEnd(18)} ${target.route.padEnd(30)} perf=${row.performance.toFixed(2)} a11y=${row.accessibility.toFixed(2)} bp=${row.bestPractices.toFixed(2)} seo=${row.seo.toFixed(2)}${row.failedA11y.length ? '  a11y失败=' + row.failedA11y.map((a) => a.id).join(',') : ''}`,
        )
      }
    }
  } finally {
    server.close()
    await chrome.kill()
  }

  let chromeVersion = ''
  try {
    chromeVersion = execFileSync('google-chrome', ['--version'], { encoding: 'utf8' }).trim()
  } catch {
    chromeVersion = ''
  }
  const summary = {
    generatedAt: new Date().toISOString(),
    commit: process.env.GIT_COMMIT || '',
    buildMode: 'production (`npm run build` → vite build, dist)',
    lighthouseVersion: JSON.parse(
      fs.readFileSync(path.join(__dirname, '..', 'node_modules', 'lighthouse', 'package.json'), 'utf8'),
    ).version,
    chromeVersion,
    runs: RUNS,
    routes: ROUTES,
    rows,
  }
  fs.writeFileSync(path.join(OUTPUT_DIR, `lighthouse-baseline-${dateTag}.json`), JSON.stringify(summary, null, 2))
  console.log(`\n汇总已写入 ${path.join(OUTPUT_DIR, `lighthouse-baseline-${dateTag}.json`)}`)
  console.log(`原始报告目录 ${rawDir}`)
}

await main()
