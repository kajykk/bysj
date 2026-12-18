# R14 无障碍与移动端验证报告

- 仓库：`bysj`（DWS 多模态心理健康风险评估与预警系统）
- 基线代码：远端分支 `feat/m1-integration`，commit `200692e`（含 M1 全部改动）
- 本次工作分支：`r14/a11y-mobile-verify`
- 执行日期：2026-12-18（Asia/Shanghai）
- 范围：三端主链路 + M1 新增页面（`/admin/model-training`、`/admin/content-governance`、`/admin/ops-dashboard`）+ 报告页异步导出交互
- 约束：仅改前端代码与测试；未改后端、未改 Alembic、未升级依赖

---

## 1. 结论摘要

| 项目 | 结果 |
| --- | --- |
| Lighthouse 可访问性（22 个页面×视口组合） | **22/22 类目分 1.00**；`/admin/content-governance` 仍残留 1 条 `td-has-header`（权重 0，Element Plus 分体表格结构导致，见 §6） |
| Lighthouse 最佳实践 | 全部 0.96；扣分来自本地审计服务器的 WebSocket 桩缺失（控制台报错），非页面缺陷 |
| 移动端 375×667 / 390×844 | **22/22 页面无整页横向溢出、无越界元素**；宽表格保留容器内横向滚动（数据表例外，见 §5） |
| 报告页异步导出 | 两个视口下均成功触发，进度条可访问名 `批量 Excel：42%`，交互后无溢出 |
| CSP 探针（21 条路由 × A/B 两档） | 全部路由渲染、零 `securitypolicyviolation`；`unsafe-eval` 可安全移除 |
| typecheck | 通过 |
| production build | 通过 |
| Vitest | 1651 个用例：1646 通过、4 skipped、**1 个既有失败**（`perf-p2-bundle.test.ts`，与本次改动无关，见 §7） |
| iOS / Android 真机 | **未验证**（无真机/云真机环境，不编造结果） |

---

## 2. 环境与口径

| 项 | 值 |
| --- | --- |
| Node / npm | v22.23.4 / 10.9.9 |
| Vite | 6.4.6 |
| Lighthouse | 13.6.0 |
| Chrome | Google Chrome 157.0.8103.38（headless=new） |
| 构建方式 | `npm run build`（Vite production，读取 `dist/`） |
| 移动视口 | 375×667，`formFactor=mobile`，Lighthouse 移动节流（RTT 150ms / 1.6Mbps / CPU 4×） |
| 桌面视口 | 1350×940，`formFactor=desktop`，无节流 |
| 采样 | 每个「页面×视口」连续 3 次，分数取中位数 |
| 审计时间 | 2026-12-18 11:21（本地，最终全量基线） |

### 2.1 审计口径说明（重要）

本环境没有可用的后端、PostgreSQL、Redis 与模型服务，无法用真实会话登录。若直接对 `http://localhost:5173` 跑 Lighthouse，所有受保护路由都会被守卫重定向到 `/login`，测到的是登录页而不是目标页。因此基线脚本对 `dist/` 做了**只读测试注入**：

1. 静态服务器返回 `index.html` 时插入同源外链 `/__r14-bootstrap.js`，在应用脚本执行前写入合法 JWT（payload 含 `role`）与 `user` 白名单字段（见 [authStorage.ts](file:///workspace/bysj-wuaotkga/frontend/src/utils/authStorage.ts)），使路由守卫放行。`dist` 产物本身未被修改。
2. 所有 `/api` 请求由脚本按后端 schema 返回桩数据，让图表/表格/看板渲染出真实内容；否则空数据会让对比度、标签类审计失真。
3. 因此：**可访问性、布局、SEO 结论可信；Performance 分数代表「本地回环 + 桩接口」下的前端开销基线，不等同生产网络/真实接口下的绝对值**。

脚本：[lighthouse-baseline.mjs](file:///workspace/bysj-wuaotkga/frontend/scripts/lighthouse-baseline.mjs)、[audit-harness.mjs](file:///workspace/bysj-wuaotkga/frontend/scripts/lib/audit-harness.mjs)。

---

## 3. Lighthouse 基线表

> 分值区间 0–1。P=Performance，A=Accessibility，BP=Best Practices，SEO=SEO。
> 原始报告（66 份，含每条 audit 的节点信息）在 `frontend/lighthouse-baseline/raw/`（已 gitignore，可用 §8 命令重生成）。

### 3.1 移动端 375×667

| 路由 | P | A | BP | SEO | A11y 残留 |
| --- | --- | --- | --- | --- | --- |
| `/user/dashboard` | 0.60 | 1.00 | 0.96 | 1.00 | — |
| `/user/risk` | 0.55 | 1.00 | 0.96 | 1.00 | — |
| `/user/assessments` | 0.51 | 1.00 | 0.96 | 1.00 | — |
| `/user/reports` | 0.72 | 1.00 | 0.96 | 1.00 | — |
| `/counselor/dashboard` | 0.64 | 1.00 | 0.96 | 1.00 | — |
| `/counselor/reviews` | 0.60 | 1.00 | 0.96 | 1.00 | — |
| `/admin/dashboard` | 0.61 | 1.00 | 0.96 | 1.00 | — |
| `/admin/reports` | 0.42 | 1.00 | 0.96 | 1.00 | — |
| `/admin/model-training`（M1） | 0.51 | 1.00 | 0.96 | 1.00 | — |
| `/admin/content-governance`（M1） | 0.57 | 1.00 | 0.96 | 1.00 | `td-has-header` |
| `/admin/ops-dashboard`（M1） | 0.60 | 1.00 | 0.96 | 1.00 | — |

### 3.2 桌面端 1350×940

| 路由 | P | A | BP | SEO | A11y 残留 |
| --- | --- | --- | --- | --- | --- |
| `/user/dashboard` | 0.85 | 1.00 | 0.96 | 1.00 | — |
| `/user/risk` | 0.82 | 1.00 | 0.96 | 1.00 | — |
| `/user/assessments` | 0.88 | 1.00 | 0.96 | 1.00 | — |
| `/user/reports` | 0.84 | 1.00 | 0.96 | 1.00 | — |
| `/counselor/dashboard` | 0.91 | 1.00 | 0.96 | 1.00 | — |
| `/counselor/reviews` | 0.90 | 1.00 | 0.96 | 1.00 | — |
| `/admin/dashboard` | 0.91 | 1.00 | 0.96 | 1.00 | — |
| `/admin/reports` | 0.89 | 1.00 | 0.96 | 1.00 | — |
| `/admin/model-training`（M1） | 0.82 | 1.00 | 0.96 | 1.00 | — |
| `/admin/content-governance`（M1） | 0.89 | 1.00 | 0.96 | 1.00 | `td-has-header` |
| `/admin/ops-dashboard`（M1） | 0.91 | 1.00 | 0.96 | 1.00 | — |

### 3.3 解读

> 表中 `/user/dashboard` 的分数在全量基线后因 A12 修复（图标 role）单独复测过，两档视口分数与基线一致（0.60 / 0.85），accessibility 均为 1.00。

- 移动端 Performance 偏低主要是 Lighthouse 4× CPU 降速 + 首屏渲染 Element Plus/ECharts 的固有成本，`/admin/reports` 0.42 为批量报告页（多 Tab + 表格 + 任务轮询）的最差项，可作为后续性能专项的基线。
- 全部页面 BP=0.96 的唯一扣分项是 `errors-in-console`：审计服务器没有 WebSocket 端点，`ws://127.0.0.1:<port>/ws/` 握手失败。真实后端环境下不应出现，基线中如实保留。
- LCP 为移动端 Performance 的主要短板（桌面端基本 0.85+），不在本轮修复范围。

---

## 4. 修复清单

### 4.1 可访问性（Lighthouse/axe 可验证）

| # | 问题（证据） | 修复 | 文件 |
| --- | --- | --- | --- |
| A1 | 面包屑直接渲染 i18n key，页面顶部显示 `nav.admin.opsDashboard`（截图可复现） | 用 `te()/t()` 翻译 `meta.title`，非 key 时回退原文；容器补 `aria-label="面包屑导航"` | [BreadcrumbNav.vue](file:///workspace/bysj-wuaotkga/frontend/src/components/common/BreadcrumbNav.vue) |
| A2 | 侧边栏折叠时菜单项无可访问名（`aria-command-name`，5+ 节点） | 每个 `el-menu-item` 显式绑定 `:aria-label="t(titleKey)"` | [SidebarMenu.vue](file:///workspace/bysj-wuaotkga/frontend/src/layouts/components/main-layout/SidebarMenu.vue) |
| A3 | 任务进度条无名称（`aria-progressbar-name`） | 进度条补 `aria-label`（任务类型 + 状态 + 百分比） | [TaskProgressNotification.vue](file:///workspace/bysj-wuaotkga/frontend/src/components/common/TaskProgressNotification.vue) |
| A4 | 已完成任务状态文字 `#5a9e3a` 在 `#eef5e8` 上仅 **2.95:1**（`color-contrast`） | 改用 `--success-strong`（浅色 5.8:1，深色主题同样达标） | 同上 |
| A5 | 用户菜单可访问名与可见文本不一致（`label-content-name-mismatch`，头像首字母被计入可见文本） | 头像装饰化，首字母改为 CSS 生成内容 `::before { content: attr(data-initials) }`，不再进入可见文本比对 | [LayoutHeader.vue](file:///workspace/bysj-wuaotkga/frontend/src/layouts/components/main-layout/LayoutHeader.vue) |
| A6 | 风险报告仪表盘/因子权重进度条无名称；异常权重会渲染 `aria-valuenow="NaN"` | 补 `aria-label`；新增 `factorPercent()` 做有限值兜底与 0–100 钳制 | [RiskReportTab.vue](file:///workspace/bysj-wuaotkga/frontend/src/views/user/components/RiskReportTab.vue) |
| A7 | 其余 6 处 `el-progress`（干预计划、干预历史、风险卡片、训练任务、批量报告、复核详情）无名称 | 统一走 `common.progressAria` 补 `aria-label` | `ActivePlanCard.vue`、`HistoryTab.vue`、`RiskStatusCard.vue`、`InterventionPlanCard.vue`、`TrainingJobCard.vue`、`AdminReportsPage.vue`、`CounselorReviewDetailPage.vue` |
| A8 | 模型训练 3 个 `el-input-number` 未与 `el-form-item` 标签关联（`label` 审计） | 补 `:aria-label`（轮次/批大小/学习率） | [TrainingActionCard.vue](file:///workspace/bysj-wuaotkga/frontend/src/views/user/components/user-model-training/TrainingActionCard.vue) |
| A9 | 实验参数滑块的 `show-input` 内部数字输入框无标签 | 新增 `labelSliderNumberInput()`，挂载后补 `aria-label` | [sliderA11y.ts](file:///workspace/bysj-wuaotkga/frontend/src/utils/sliderA11y.ts)、[ExperimentTab.vue](file:///workspace/bysj-wuaotkga/frontend/src/views/user/components/ExperimentTab.vue) |
| A10 | 分页「每页条数」下拉无可访问名（`label` 审计，Counselor/PageTable 等） | 新增 `labelPageSizeSelect()`，挂载及断点切换后补 `aria-label` | [paginationA11y.ts](file:///workspace/bysj-wuaotkga/frontend/src/utils/paginationA11y.ts)、[PageTable.vue](file:///workspace/bysj-wuaotkga/frontend/src/components/common/PageTable.vue)、`CounselorReviewListPage.vue`、`AdminAccountsPage.vue`、`MisclassifiedTable.vue` |
| A11 | 复核筛选下拉缺少名称（虽然 `el-form-item` 已关联，仍显式补强） | `el-select` 补 `:aria-label` | [CounselorReviewListPage.vue](file:///workspace/bysj-wuaotkga/frontend/src/views/counselor/CounselorReviewListPage.vue) |
| A12 | 风险趋势图标 `<i class="el-icon" aria-label>` 无合法 role（`aria-prohibited-attr`，3 次采样中偶发 1 次） | 补 `role="img"` | [RiskStatusCard.vue](file:///workspace/bysj-wuaotkga/frontend/src/views/user/components/user-dashboard/RiskStatusCard.vue) |

### 4.2 移动端布局（375×667 / 390×844）

| # | 问题（证据） | 修复 | 文件 |
| --- | --- | --- | --- |
| M1 | `useBreakpoint` 只在 resize 事件更新宽度；移动端 `meta viewport` 生效后不再触发 resize，`isMobile` 可能停在 `false`，小屏仍渲染桌面分页（实测 375px 下 `total/sizes` 仍在） | 挂载后立即校准一次宽度，再订阅 resize | [useBreakpoint.ts](file:///workspace/bysj-wuaotkga/frontend/src/composables/useBreakpoint.ts) |
| M2 | 内容治理页头部「历史查询」被标题挤成竖排文字（逐字换行） | BentoCell 小屏 header 换行，操作区独占整行 | [BentoCell.vue](file:///workspace/bysj-wuaotkga/frontend/src/components/common/BentoCell.vue) |
| M3 | 评估历史页 daterange 默认 360px 宽，375 屏溢出容器 54px | 小屏筛选项独占一行，控件宽度收敛 100% | [FilterBar.vue](file:///workspace/bysj-wuaotkga/frontend/src/components/common/FilterBar.vue) |
| M4 | 模型训练「模型制品」长路径不换行，表格被撑到 418px（溢出 43px） | 内容单元格允许断行，标签列小屏收窄 | [TrainingArtifactsCard.vue](file:///workspace/bysj-wuaotkga/frontend/src/views/user/components/user-model-training/TrainingArtifactsCard.vue) |
| M5 | 内容治理表格「操作」列固定右侧，375px 下遮住内容摘要，首屏只能看到 ID + 操作 | 小屏隐藏 ID/创建时间列，取消操作列固定，保证首屏先看到内容摘要 | [AdminContentGovernancePage.vue](file:///workspace/bysj-wuaotkga/frontend/src/views/admin/AdminContentGovernancePage.vue) |
| M6 | 任务进度浮层 340px 固定在右下，375px 下遮挡页面底部操作区 | 小屏改为贴底通栏、列表限高 30vh、适配 `safe-area-inset-bottom` | [TaskProgressNotification.vue](file:///workspace/bysj-wuaotkga/frontend/src/components/common/TaskProgressNotification.vue) |
| M7 | 复核/账号/误分类分页在 375px 仍渲染 `total/sizes`，分页条挤压 | 小屏收敛为 `prev, pager, next` | `CounselorReviewListPage.vue`、`AdminAccountsPage.vue`、`MisclassifiedTable.vue` |

### 4.3 i18n 与脚本同步

| # | 变更 |
| --- | --- |
| I1 | 新增文案键（中/英）：`common.progressAria`、`common.pageSizeAria`、`layout.breadcrumbAria`、`riskReport.scoreAria`、`riskReport.factorImportanceAria`、`userModelTraining.progressAria`；中英文键集保持一一对应 |
| I2 | [csp-probe.mjs](file:///workspace/bysj-wuaotkga/frontend/scripts/csp-probe.mjs) 增加 M1 路由 `/admin/content-governance`、`/admin/ops-dashboard`（admin 探测清单 11→13，合计 19→21 条），日志改为动态计数 |
| I3 | [take_screenshots.mjs](file:///workspace/bysj-wuaotkga/frontend/scripts/take_screenshots.mjs) 增加 `06-content-governance`、`07-ops-dashboard` 两张截图配置（需真实后端凭据才会实际出图，见 §6） |
| I4 | 新增可复现脚本与 npm 命令：`npm run audit:lighthouse`、`npm run audit:mobile`；审计输出目录已加入 `.gitignore` |
| I5 | **CSP 探针假绿修复**：其登录种子原本写 `probe-token`（非 JWT）且 user 含 `tenant_id`，会被 `authStorage` 白名单判非法并清空，21 条路由实际全跳 `/login`。改为合法 JWT + 白名单字段 + onboarding 标记 | [csp-probe.mjs](file:///workspace/bysj-wuaotkga/frontend/scripts/csp-probe.mjs) |
| I6 | **M1 侧栏图标缺失**：`dashboard`、`shield-check` 未加入本地 Tabler 子集，运行时会请求 `https://api.iconify.design`，被生产 CSP `connect-src 'self'` 拦截（图标空白；探针修复后暴露 26 条违规）。加入生成清单并重建子集（34 个图标），违规 26→0 | [gen-tabler-subset.mjs](file:///workspace/bysj-wuaotkga/frontend/scripts/gen-tabler-subset.mjs)、[tabler-subset.ts](file:///workspace/bysj-wuaotkga/frontend/src/icons/tabler-subset.ts) |

---

## 5. 移动端检查结果

脚本：[mobile-layout-audit.mjs](file:///workspace/bysj-wuaotkga/frontend/scripts/mobile-layout-audit.mjs)（headless Chrome 视口模拟 + 真实触控/移动 UA，两档视口）。

| 检查项 | 结果 |
| --- | --- |
| 整页横向溢出（`scrollWidth > innerWidth`） | 22/22 组合均为 0 |
| 可见元素越界（右边界超出视口） | 22/22 组合均为 0 |
| 组件内横向滚动容器 | 5 个路由存在（`/user/risk` tabs、`/user/assessments`、`/counselor/reviews`、`/admin/reports`、`/admin/content-governance` 表格）。属数据表/标签页的容器内滚动，页面本身不溢出，符合 WCAG 1.4.10 对二维数据表的豁免 |
| 异步导出交互（375 与 390） | 均成功：填写 Excel 数据 → 点击「异步导出」→ `.excel-job` 出现 → 轮询推进到 42%；进度条 `aria-label="批量 Excel：42%"`；交互后无溢出 |
| 控制台错误 | 仅 `ws://.../ws/` WebSocket 握手失败（审计服务器未提供 WS），无 JS 运行时错误 |

截图（22 张，`frontend/mobile-layout-audit/*.png`，已 gitignore）保留了两档视口下每个页面的整页快照，可用于人工复核。

### 5.1 CSP 探针结果（脚本同步后）

| 项 | 结果 |
| --- | --- |
| 路由覆盖 | 21 条（学生 8 / 管理员 13），含 M1 的 `content-governance`、`ops-dashboard` |
| 渲染自检（A 档 `script-src 'self'`） | 21/21 已渲染且未跳转 `/login` |
| `securitypolicyviolation` | A 档 0 条、B 档 0 条 |
| 裁定 | 产物不依赖 `eval`，`unsafe-eval` 可移除；A/B 渲染文本长度仅 1 条路由相差 1 字符（异步渲染时序），不影响裁定 |

> 说明：修复前该脚本的登录种子不符合 `utils/authStorage.ts` 契约，所有路由会被重定向到登录页，得到「0 违规」的假绿；同时 M1 两个侧栏图标因未打入本地子集而触发 `api.iconify.design` 请求（26 条 `connect-src` 违规）。两处均已修复。

---

## 6. 未验证项与已知限制

1. **iOS / Android 真机：未验证。** 本环境没有真机或云真机，未执行 Safari/Chrome 真机测试；不提供任何真机结论。移动端结论仅代表 Chromium 视口模拟。
2. **真实后端联调：未执行。** 基线使用登录态种子 + API 桩数据；真实鉴权、真实数据量、真实 WebSocket 对布局与性能的影响未覆盖。
3. **截图产物：未重新生成。** `frontend/public/screenshots/` 下的 PNG 需要真实后端与 `E2E_*` 账号才能产出；本轮只更新了截图脚本清单，未伪造新图。
4. **`td-has-header`（`/admin/content-governance`）：本轮确认不修复，仅保留说明。** Element Plus 将表头与表体渲染为两个 `<table>`，表体单元格没有同表 `<th>`，axe 因此判定缺少表头关联；Lighthouse 该类目权重为 0，类目分仍为 1.00。彻底修复需要替换表格渲染或注入表头语义，超出本轮「表单标签/aria/对比度/键盘」范围，作为已知问题记录，后续随组件升级或表格重构处理。
5. **键盘全链路走查：部分覆盖。** 已确认全局 `:focus-visible` 样式与既有 `SkipLink` 生效，修复项均为原生按钮/输入框；但未做完整的 Tab 顺序人工走查与焦点陷阱测试。
6. **深色主题、英文界面**未纳入本轮 Lighthouse 基线（仅中文 + 浅色）。
7. **既有测试失败**：`src/config/perf-p2-bundle.test.ts:120` 断言 `vite.config.ts` 含 `brotliCompress`，但配置已改为 gzip（两文件最后修改均为基线 commit `def1c84`，与本次改动无关）。未修改该断言，避免把既有口径问题混入 R14。

---

## 7. 测试与构建结果

| 命令 | 结果 |
| --- | --- |
| `npm run typecheck` | 通过（`vue-tsc --noEmit`） |
| `npm run build` | 通过（Vite production，`dist/` 生成成功） |
| `npx eslint <本次改动文件>` | 0 error；仅 1 条既有 `vue/attributes-order` warning（`TaskProgressNotification.vue` 原模板） |
| `npx vitest run`（全量） | 136 个测试文件：135 通过 / 1 失败；1651 用例：1646 通过 / 4 skipped / 1 失败（既有 `perf-p2-bundle`） |
| R14 定向测试 | 5 个文件、38 用例全部通过 |
| `node scripts/csp-probe.mjs` | 21/21 路由渲染；A/B 两档 `securitypolicyviolation` 均为 0 |

新增/改写的回归测试：

- [BreadcrumbNav.test.ts](file:///workspace/bysj-wuaotkga/frontend/src/components/common/BreadcrumbNav.test.ts)：面包屑渲染译文而非 key、容器可访问名、非 key 回退。
- [TaskProgressNotification.test.ts](file:///workspace/bysj-wuaotkga/frontend/src/components/common/TaskProgressNotification.test.ts)：region 名称/`aria-live`、进度条名称含类型/状态/百分比。
- [paginationA11y.test.ts](file:///workspace/bysj-wuaotkga/frontend/src/utils/paginationA11y.test.ts)：分页条数下拉补标签、结构缺失静默返回。
- [sliderA11y.test.ts](file:///workspace/bysj-wuaotkga/frontend/src/utils/sliderA11y.test.ts)：滑块数字输入框补标签。
- [useBreakpoint.test.ts](file:///workspace/bysj-wuaotkga/frontend/src/composables/useBreakpoint.test.ts)：新增「挂载后校准 980→375」回归用例。

---

## 8. 复现命令

```bash
cd frontend
npm ci

# 1) 构建（Lighthouse 与移动端检查都读取 dist）
npm run build

# 2) Lighthouse 基线（需本机 Chrome；无 Chrome 时脚本以退出码 2 失败且不产出分数）
npm run audit:lighthouse                    # 默认每档 1 次
node scripts/lighthouse-baseline.mjs --runs=3
# 单页复核：
node scripts/lighthouse-baseline.mjs --only=/admin/ops-dashboard --runs=3
# 输出：frontend/lighthouse-baseline/lighthouse-baseline-YYYYMMDD.json + raw/*.json

# 3) 移动端布局 + 异步导出交互
npm run audit:mobile
# 输出：frontend/mobile-layout-audit/mobile-layout-audit.json + 22 张整页截图

# 4) 质量门
npm run typecheck
npx vitest run

# 5) CSP 路由探测（需按 docs 启动可访问的后端 + nginx CSP 头）
node scripts/csp-probe.mjs
```

> `npm run audit:*` 依赖 `dist/` 与系统 Chrome；脚本使用同源引导脚本 + API 桩建立登录态，不修改 `dist/`，也不写入任何真实凭据。
