#!/usr/bin/env node
/**
 * L3 包体预算门禁：构建后校验 dist 中 JS/CSS 体积，防止无感膨胀。
 *
 * 预算为硬上限（非目标值），按当前构建实测留出约 12%-24% 余量；
 * 接近上限时优先拆分/延迟加载，确需调整必须在评审中说明。
 */
import { readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = fileURLToPath(new URL('..', import.meta.url))
const DIST = join(ROOT, 'dist')
const KIB = 1024

const BUDGETS = {
  maxSingleJs: 768 * KIB,
  maxSingleCss: 320 * KIB,
  maxTotalJs: 3200 * KIB,
  maxTotalCss: 512 * KIB,
}

function walk(dir) {
  const files = []
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name)
    if (entry.isDirectory()) files.push(...walk(full))
    else if (entry.isFile()) files.push(full)
  }
  return files
}

const kib = (bytes) => `${(bytes / KIB).toFixed(1)} KiB`

try {
  statSync(DIST)
} catch {
  console.error(`[bundle-budget] FAILED: dist 不存在，请先执行 npm run build`)
  process.exit(1)
}

const assets = walk(DIST)
  .filter((file) => file.endsWith('.js') || file.endsWith('.css'))
  .map((file) => ({ file: relative(ROOT, file), size: statSync(file).size }))

const js = assets.filter((a) => a.file.endsWith('.js'))
const css = assets.filter((a) => a.file.endsWith('.css'))
const largest = (items) =>
  items.reduce(
    (max, item) => (item.size > max.size ? item : max),
    { file: '(none)', size: 0 },
  )
const sum = (items) => items.reduce((total, item) => total + item.size, 0)

const largestJs = largest(js)
const largestCss = largest(css)
const totalJs = sum(js)
const totalCss = sum(css)

const violations = []
if (largestJs.size > BUDGETS.maxSingleJs) {
  violations.push(
    `单 JS 最大 ${kib(largestJs.size)} > ${kib(BUDGETS.maxSingleJs)} (${largestJs.file})`,
  )
}
if (largestCss.size > BUDGETS.maxSingleCss) {
  violations.push(
    `单 CSS 最大 ${kib(largestCss.size)} > ${kib(BUDGETS.maxSingleCss)} (${largestCss.file})`,
  )
}
if (totalJs > BUDGETS.maxTotalJs) {
  violations.push(`JS 总量 ${kib(totalJs)} > ${kib(BUDGETS.maxTotalJs)}`)
}
if (totalCss > BUDGETS.maxTotalCss) {
  violations.push(`CSS 总量 ${kib(totalCss)} > ${kib(BUDGETS.maxTotalCss)}`)
}

console.log(
  `[bundle-budget] JS ${js.length} files ${kib(totalJs)} (max ${kib(largestJs.size)}), ` +
    `CSS ${css.length} files ${kib(totalCss)} (max ${kib(largestCss.size)})`,
)

if (violations.length > 0) {
  console.error('[bundle-budget] FAILED')
  for (const violation of violations) console.error(`  - ${violation}`)
  process.exit(1)
}
console.log('[bundle-budget] OK')
