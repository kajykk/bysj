#!/usr/bin/env node
/**
 * R14 移动端布局与关键交互检查（375×667 / 390×844）。
 *
 * 检查项：
 *   1. 整页横向溢出：documentElement.scrollWidth > innerWidth。
 *   2. 逐元素越界：可见元素右边界超出视口（排除移动端抽屉、离屏节点）。
 *   3. 报告页异步导出交互：在 375 宽度下填写并点击「异步导出」，
 *      检查进度区域出现、进度条有可访问名、且交互后仍无横向溢出。
 *
 * 用法：
 *   npm run build
 *   node scripts/mobile-layout-audit.mjs
 *   node scripts/mobile-layout-audit.mjs --only=/admin/ops-dashboard
 *
 * 说明：本脚本只做「布局/交互可观测事实」采集，不替代 iOS/Android 真机验证。
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { chromium } from 'playwright'
import { AUDIT_ROUTES, startAuditServer } from './lib/audit-harness.mjs'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const DIST = path.join(__dirname, '..', 'dist')
const argv = process.argv.slice(2)
const argValue = (name, fallback) => {
  const hit = argv.find((a) => a.startsWith(`--${name}=`))
  return hit ? hit.split('=').slice(1).join('=') : fallback
}
const ONLY = argValue('only', '')
const OUTPUT_DIR = path.resolve(__dirname, '..', argValue('output-dir', 'mobile-layout-audit'))

const VIEWPORTS = [
  { key: '375x667', width: 375, height: 667 },
  { key: '390x844', width: 390, height: 844 },
]

/** 在页面内采集溢出事实。只统计「可见且参与了布局」的元素，避免误报离屏抽屉。 */
function collectOverflow() {
  const vw = window.innerWidth
  const docW = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth)
  const offenders = []
  // 组件内部的横向滚动容器（Element Plus 表格/tabs）：内部宽于视口但被自身滚动条收敛，
  // 不算页面溢出；单独记录，便于区分「设计上的表格横滑」与「页面被撑破」。
  const SCROLLER_SELECTOR = '.el-scrollbar, .el-table__header-wrapper, .el-table__body-wrapper, .el-tabs__nav-wrap'
  const scrollContainers = []
  for (const el of document.querySelectorAll(SCROLLER_SELECTOR)) {
    if (el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0) {
      scrollContainers.push({
        cls: String(el.className).slice(0, 80),
        clientWidth: el.clientWidth,
        scrollWidth: el.scrollWidth,
      })
    }
  }
  const isOffCanvas = (el) => !!el.closest('.layout-aside.collapsed')
  const inScroller = (el) => !!el.closest(SCROLLER_SELECTOR)
  for (const el of document.querySelectorAll('body *')) {
    const rect = el.getBoundingClientRect()
    if (rect.width === 0 || rect.height === 0) continue
    if (isOffCanvas(el) || inScroller(el)) continue
    const style = getComputedStyle(el)
    if (style.visibility === 'hidden' || style.display === 'none') continue
    // 弹层/浮层本身可超出视口（抽屉关闭态、toast 容器），不当作内容溢出
    if (el.closest('.el-overlay, .el-popper, .el-message, .el-notification')) continue
    if (rect.right > vw + 1) {
      // 只保留最外层越界元素，避免父子重复计数
      if (offenders.some((item) => item.el.contains(el))) continue
      offenders.push({
        el,
        tag: el.tagName.toLowerCase(),
        cls: String(el.className).slice(0, 100),
        left: Math.round(rect.left),
        right: Math.round(rect.right),
        width: Math.round(rect.width),
        text: (el.textContent || '').trim().slice(0, 60),
      })
    }
  }
  return {
    viewportWidth: vw,
    documentWidth: docW,
    horizontalOverflow: docW > vw + 1,
    offenders: offenders.slice(0, 15).map(({ tag, cls, left, right, width, text }) => ({
      tag, cls, left, right, width, text,
    })),
    scrollContainers,
  }
}

async function settle(page) {
  await page.waitForSelector('#main-content, .login-page', { timeout: 20_000 }).catch(() => {})
  await page.waitForTimeout(1200)
}

async function runReportAsyncExport(page) {
  // 任务进度浮层（真实存在的已完成任务）会盖住页面底部，真实用户可关闭；
  // 先关闭它再操作导出，避免把「浮层遮挡」误判成导出按钮不可点。
  const notification = page.locator('.task-progress-notification')
  let dismissed = false
  if (await notification.isVisible().catch(() => false)) {
    const close = notification.locator('button[aria-label="关闭"]').first()
    if (await close.isVisible().catch(() => false)) {
      await close.click()
      dismissed = true
    }
  }
  const card = page.locator('.excel-card')
  await card.locator('textarea').fill('[{"user_id":1,"risk_level":"3"}]')
  await card.locator('input').nth(0).fill('user_id,risk_level')
  await card.locator('input').nth(1).fill('r14-batch.xlsx')
  await card.getByRole('button', { name: '异步导出' }).click()
  await page.waitForSelector('.excel-job', { timeout: 10_000 })
  // 异步任务每 5s 轮询一次；等一次轮询落地，验证进度确实推进（桩返回 42%）
  await page
    .waitForFunction(
      () => {
        const el = document.querySelector('.excel-job .el-progress')
        return !!el && /42/.test(el.getAttribute('aria-label') || '')
      },
      { timeout: 9_000 },
    )
    .catch(() => {})
  await page.waitForTimeout(300)
  const progressLabel = await page
    .locator('.excel-job .el-progress')
    .first()
    .getAttribute('aria-label')
  return {
    notificationDismissed: dismissed,
    excelJobVisible: await page.locator('.excel-job').isVisible(),
    progressAriaLabel: progressLabel,
  }
}

async function main() {
  if (!fs.existsSync(path.join(DIST, 'index.html'))) {
    console.error('未找到 dist/index.html，请先执行 `npm run build`。')
    process.exit(2)
  }
  fs.mkdirSync(OUTPUT_DIR, { recursive: true })
  const server = await startAuditServer({ distDir: DIST })
  const browser = await chromium.launch({ channel: 'chrome', args: ['--no-sandbox'] })
  const routes = AUDIT_ROUTES.filter((r) => !ONLY || r.route === ONLY)
  const results = []

  try {
    for (const viewport of VIEWPORTS) {
      for (const target of routes) {
        server.setRole(target.role)
        const context = await browser.newContext({
          viewport: { width: viewport.width, height: viewport.height },
          deviceScaleFactor: 2,
          isMobile: true,
          hasTouch: true,
          locale: 'zh-CN',
        })
        const page = await context.newPage()
        const consoleErrors = []
        page.on('console', (msg) => {
          if (msg.type() === 'error') consoleErrors.push(msg.text().slice(0, 200))
        })
        page.on('pageerror', (error) => consoleErrors.push(`PAGEERROR ${String(error).slice(0, 200)}`))

        await page.goto(`${server.baseUrl}${target.route}`, { waitUntil: 'load' })
        await settle(page)
        const before = await page.evaluate(collectOverflow)
        let interaction = null
        if (target.route === '/admin/reports') {
          interaction = await runReportAsyncExport(page)
        }
        const after = interaction ? await page.evaluate(collectOverflow) : null

        const shotBase = `${target.name}__${viewport.key}`
        await page.screenshot({ path: path.join(OUTPUT_DIR, `${shotBase}.png`), fullPage: true })

        const row = {
          route: target.route,
          name: target.name,
          viewport: viewport.key,
          before,
          after,
          interaction,
          consoleErrors,
          screenshot: path.join(OUTPUT_DIR, `${shotBase}.png`),
        }
        results.push(row)
        const flag = before.horizontalOverflow || (after?.horizontalOverflow ?? false)
        console.log(
          `${viewport.key} ${target.route.padEnd(30)} ${flag ? 'OVERFLOW' : 'ok'} docW=${before.documentWidth}` +
            (before.offenders.length ? ` offenders=${before.offenders.length}` : '') +
            (before.scrollContainers.length ? ` innerScroll=${before.scrollContainers.length}` : '') +
            (interaction ? ` exportProgressLabel=${interaction.progressAriaLabel || 'MISSING'}` : ''),
        )
        if (consoleErrors.length) console.log(`   consoleErrors: ${consoleErrors.slice(0, 3).join(' | ')}`)
        await context.close()
      }
    }
  } finally {
    await browser.close()
    server.close()
  }

  const summary = {
    generatedAt: new Date().toISOString(),
    viewports: VIEWPORTS,
    note: 'headless Chromium 视口模拟，不等同 iOS/Android 真机验证',
    results,
  }
  const outFile = path.join(OUTPUT_DIR, 'mobile-layout-audit.json')
  fs.writeFileSync(outFile, JSON.stringify(summary, null, 2))
  console.log(`\n汇总已写入 ${outFile}`)
}

await main()
