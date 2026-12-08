# 管理员账号生命周期闭环 - 实施计划

## Task 1: 账号安全字段、迁移与 token 版本失效基座
- **Status**: `completed`
- **Completion Evidence**:
  - ORM 新增 `must_change_password`/`token_version`；迁移 `s3b4c5d6e7f8` 接在唯一 head `r2a3b4c5d6e7` 后。
  - 临时 SQLite 库从 `r2a3b4c5d6e7` 升级到 head 后两列非空默认 0/false，插入存量形态用户得到 `(0, 0)`；降级后两列移除，输出 `migration upgrade/default/downgrade: PASS`。
  - 新增版本失配、历史无 `ver` token、WS 旧版本拒绝测试；`36 passed`（账号生命周期 + auth flow + auth p0p1 + websocket auth），命令退出码 0。
  - 兼容 unit 测试中手工构造的裸 `User`：将非 int/bool 的缺失或伪版本归一为 0，修复旧 token 单元测试而不放宽真实 ORM 校验。
  - 2026-12-06 PostgreSQL 18 实测发现 ORM `server_default=func.false()` 编译为非法 `false()`；已改为 `text("false")`，迁移同步使用 `sa.text("false")`，随后 PG 建表与并发脚本通过。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 为 `users` 增加 `must_change_password`（非空，默认 false）与 `token_version`（非空，默认 0），同步 ORM 与最新 Alembic 增量迁移及降级。
  - 签发 access/refresh token 时携带当前 `token_version`；HTTP 认证、refresh 轮换和 WebSocket 握手校验版本，历史无 `ver` 声明的 token 按 0 兼容。
  - 提供服务层统一能力：递增版本并撤销该用户全部有效 refresh session；复用现有 session 撤销与 jti/blocklist 机制，避免只改 access token 而留下 refresh 旁路。
  - 保持登录、注册、自助改密、既有测试 token 和 SQLite/PostgreSQL 行为兼容；所有显式 `load_only` 补上认证所需列。
- **Acceptance Criteria Addressed**: AC-4, AC-8
- **Test Requirements**:
  - `rule` TR-1.1: 迁移可在当前最新版本上升级/降级，ORM 字段默认值正确；存量用户升级后 `must_change_password=false`、`token_version=0`，证据为迁移测试或真实临时库执行结果。
  - `rule` TR-1.2: 版本递增前签发的 access/refresh 在递增后分别被 HTTP 401 和刷新流程拒绝；新登录 token 使用新版本；WebSocket 旧版本握手被拒。
  - `rule` TR-1.3: 未携带版本声明的历史测试/兼容 token 在用户版本为 0 时仍可按原规则认证，版本大于 0 后被拒绝；既有 auth/RBAC 目标测试无回归。
- **Notes**: 不在这里实现管理员接口或强制改密响应；只建立可复用失效机制。

## Task 2: 后端强制改密闭环
- **Status**: `completed`
- **Completion Evidence**:
  - 登录、profile、update-profile 返回 `must_change_password`；`get_current_user` 对业务请求统一抛出 `PASSWORD_CHANGE_REQUIRED`（403），仅放行本人 GET profile、PUT change-password、POST logout。
  - 自助改密及邮箱验证码/旧重置 token 路径清除标记并调用统一会话失效；refresh 不被一刀切阻断，但新 access 仍受强制限制。
  - 新增测试覆盖业务端点拒绝、profile 可读、错误旧密码不清标记、成功改密清标记与版本递增、登录标记及 refresh 后仍受限；包含在上述 `36 passed` 中。
  - 说明：TR-2.3 的既有邮箱重置路径已做代码与既有 auth 回归验证，专属邮件交互仍由 Task 7 全量相关测试兜底。
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 登录响应与本人 profile 返回 `must_change_password`；管理员创建/重置的账号将其置为 true。
  - 在认证依赖中统一实施“仅本人 profile、自助改密、登出可访问，其余业务端点拒绝”的限制，错误码为 `PASSWORD_CHANGE_REQUIRED`，HTTP 状态与现有异常处理风格一致。
  - 自助改密成功后清除标记；确保旧密码校验、密码强度、邮箱验证码找回密码等既有路径不会误留强制状态或产生绕过。
  - 明确并实现刷新 token 在强制改密期间的行为：允许用于恢复会话，但不能绕过业务限制；登出始终可用。
- **Acceptance Criteria Addressed**: AC-4, AC-5, AC-8
- **Test Requirements**:
  - `rule` TR-2.1: 标记为 true 的用户访问至少一个普通用户、咨询师、管理员业务端点均收到 `PASSWORD_CHANGE_REQUIRED`，而 profile、自助改密、登出可访问；其他匿名/权限错误不被意外改变。
  - `rule` TR-2.2: 使用正确旧密码改密后标记清除，原 refresh session 按既有改密策略处理，重新获取的 access 可正常访问；错误旧密码/弱密码不会清除标记。
  - `rule` TR-2.3: 邮箱验证码重置密码成功后的标记行为符合既定规则，既有 auth flow 测试通过，无绕过 `/auth/change-password` 的路径。
- **Notes**: 不把 `/auth/refresh` 一刀切屏蔽，否则 access 过期后用户会被困在改密页；但刷新后的会话仍必须受限制。

## Task 3: 管理员账号 schema、列表检索与创建
- **Status**: `completed`
- **Completion Evidence**:
  - `GET/POST /api/v1/admin/accounts` 已实现；分页、筛选、转义模糊搜索、邮箱盲索引、资料批量查询、脱敏和角色可见性均有真实 API 测试。
  - `test_account_create_role_matrix_profiles_conflicts_and_audit` 覆盖三类创建权限、super_admin 拒绝、冲突、profile/counselor profile、临时标记及安全审计；`test_non_platform_and_cross_tenant_admins_cannot_list_accounts` 覆盖非平台与跨租户。
  - 2026-12-06 账号生命周期文件 13 passed；上述 TR-3.1–3.4 均有对应断言。创建操作也进入管理员串行锁并在锁后重读 actor，避免鉴权后降权仍创建账号。
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 新增独立账号管理 schemas/service/router 模块，挂载到现有 `/admin` 或等价平台管理前缀；保持 `admin.py` 既有职责，不制造新的大文件。
  - 实现分页列表：默认 20、最大 100，返回 id、username、脱敏邮箱展示所需字段、role、status、tenant_id、last_login_at、created_at、must_change_password 及资料摘要；支持 role/status 与用户名模糊、完整邮箱精确搜索，排除 deleted 和其他租户。
  - 实现创建 user/counselor；super_admin 额外可创建 admin；固定默认租户，复用用户名/邮箱规范化与唯一检查、密码字节校验、异步 bcrypt；初始化 UserProfile，咨询师初始化 CounselorProfile，设置临时密码强制标记并记录审计。
  - 处理并发唯一冲突与事务回滚，确保不产生半截资料；响应模型过滤敏感字段。
- **Acceptance Criteria Addressed**: AC-1, AC-2, AC-5, AC-8
- **Test Requirements**:
  - `rule` TR-3.1: 列表分页、默认/最大页大小、角色/状态筛选、用户名部分匹配、邮箱完整匹配、无结果和排除 deleted/跨租户均符合预期，查询无 N+1。
  - `rule` TR-3.2: admin 可创建 user/counselor，super_admin 还可创建 admin；越权创建 admin/super_admin、非法角色、弱/超长密码、重复用户名/邮箱均被拒绝且无 User/UserProfile/CounselorProfile 脏记录。
  - `rule` TR-3.3: 创建咨询师后 CounselorProfile 存在，所有新建账号 `must_change_password=true` 且可使用所设密码登录；响应与审计 detail 不含明文密码、哈希或 token。
  - `rule` TR-3.4: 非平台角色、非默认租户 admin 和直接伪造租户头的调用均返回 403；平台 admin/super_admin 的合法范围符合 FR-2/FR-6。
- **Notes**: 列表对 admin 是否显示其他管理员：仅 super_admin 可见 admin 目标；admin 列表默认只返回其可管辖的 user/counselor，避免暴露越权目标详情。

## Task 4: 启停、角色调整、管理员重置与防锁死
- **Status**: `completed`
- **Completion Evidence**:
  - `test_status_role_reset_invalidate_sessions_and_write_safe_audit` 验证停用/启用/调角色/重置后的版本递增、access+refresh 失效、counselor profile、临时密码登录与安全审计；`test_target_authorization_matrix_and_cross_tenant_hidden` 验证角色矩阵、super_admin 不可操作和跨租户 404。
  - `test_self_and_last_admin_protection` 验证自我停用/降权/重置均 409 且版本不变，以及最后 active 管理员服务不变量；`test_noop_mutation_still_rechecks_actor_after_lock` 验证状态/角色未变化的提前返回也不能绕过锁后重新授权。
  - TR-4.5：并发控制采用 PostgreSQL 对默认租户全部 `admin/super_admin` 的固定顺序行锁，SQLite 用同一集合 no-op 写事务串行化；锁后重新授权并在同一事务内统计 active 管理员。`test_self_and_last_admin_protection` 覆盖最后管理员计数分支及第二个管理员存在时的合法降级，未声称完成“两个 super_admin 互相降级/停用”的并发测试——该场景被角色矩阵禁止。另在隔离 PostgreSQL 18 实例（127.0.0.1:55439，独立临时库）以两个真实异步会话执行合法竞态：`revocation-while-waiting: PASS` 为等待锁期间 actor 被降权后锁后拒绝，`two-legal-concurrent-updates: PASS` 为两个合法 super_admin 并发停用不同普通用户均成功并各写审计。脚本为一次性验证，未写入仓库。
  - 限制：完整 Alembic 空库链在历史 `5f2c9d3a1b7e` 处因初始基线未建 `users` 表而失败，属于既定“不重建空库基线”范围；本次增量的 SQLite 升级/降级已通过，PG 验证使用当前 ORM 建表，不声称完整 PG 迁移链通过。
- **Priority**: high
- **Depends On**: Task 2, Task 3
- **Description**:
  - 实现 active/inactive 切换、角色调整和管理员重置密码端点；按操作者角色计算可管理目标集合，禁止 super_admin、跨租户、deleted、不存在/越权目标。
  - 禁止自我停用、自我降级和管理员重置自己的密码；停用或降级前在事务内检查平台默认租户 active admin/super_admin 数量，防止最后可用管理员被移除。
  - 状态/角色/密码变更成功后递增 `token_version` 并撤销全部 refresh session；重置密码同时设置 `must_change_password=true`，启停与角色调整不任意改变该标记。
  - 每个成功操作写审计；失败/拒绝不写成功审计；对“目标不存在”和“无权操作”采用不会泄露跨租户账号存在性的响应。
- **Acceptance Criteria Addressed**: AC-2, AC-3, AC-4, AC-5, AC-8
- **Test Requirements**:
  - `rule` TR-4.1: admin 对 user/counselor 的合法启停/互调成功，对 admin/super_admin 的列表外直接 ID 操作失败；super_admin 对 admin 与 user/counselor 的合法操作成功，两类操作者均不能操作 super_admin。
  - `rule` TR-4.2: 自我停用、自我降级、自我重置密码均失败且状态/角色/版本/session 不变；最后一个 active 平台管理员的停用/降级被拒绝，存在第二个可用管理员时成功。
  - `rule` TR-4.3: 停用、角色调整、重置后旧 access/refresh/WS 失效；重新登录后分别呈现 inactive 拒绝、新角色权限、强制改密状态；启用账号不会复活旧会话。
  - `rule` TR-4.4: 每次成功变更产生正确 action/target/operator/tenant/IP 审计，detail 仅含非敏感前后值；被拒绝操作无成功审计，密码与哈希不出现在响应和审计中。
  - `rule` TR-4.5: 通过管理员集合锁与事务内计数保证并发变更不会把 active 管理员数量降为 0；测试覆盖最后管理员计数分支、非最后管理员合法操作和锁后复核。角色矩阵使 super_admin 成为不可被他人停用/降级且不能自我操作的最终操作者，因此不构造非法的 super_admin 互相操作并发场景。
- **Notes**: 若 SQLite 与 PostgreSQL 的行锁能力不同，使用可移植的原子条件更新或串行化等价方案；不能仅靠先 count 后 update 的明显 TOCTOU 检查。

## Task 5: 管理员账号管理前端
- **Status**: `completed`
- **Completion Evidence**:
  - TR-5.1 自评 **4/5**：创建、筛选、分页、启停确认、角色调整、重置弹窗、自我操作禁用、成功刷新和错误反馈完整；真实浏览器完成管理员登录、进入账号页和创建临时用户，列表出现新账号及“待修改”。扣分点：窄屏下操作列较拥挤，未做额外视觉回归；既有面包屑 i18n 键问题不在本任务范围内。
  - TR-5.2：Review Cycle 1 时 `AdminAccountsPage.test.ts` 为 6 项、`AccountDialogs.test.ts` 为 3 项，合计 9 passed；后续错误反馈测试已扩充，当前数量与结果见 Task 12/15，不以旧计数作为最终值。
  - TR-5.3：`npm.cmd run typecheck` 退出码 0；前端全量 129 files / 1568 passed / 4 skipped；`npm.cmd run build` 退出码 0；本轮变更文件限定 ESLint 退出码 0、无输出。i18n 与菜单清单测试已同步。
- **Priority**: high
- **Depends On**: Task 4
- **Description**:
  - 扩展 admin API 与 TypeScript 类型，覆盖列表、创建、启停、改角色、重置密码及业务错误码；不把 token 或密码写入持久存储/日志。
  - 新增账号管理页面、路由和侧边栏入口，复用现有 Element Plus 表格、分页、搜索、弹窗与权限配置；根据 auth store 角色控制 admin 选项与危险操作，同时以服务端结果为准。
  - 实现创建用户/咨询师/管理员（仅 super_admin）、状态切换确认、角色调整、重置临时密码表单；当前账号的停用/降级/重置入口禁用并说明原因。
  - 补齐加载、空态、提交中、字段校验、唯一冲突、最后管理员、越权、网络/限流错误反馈及成功后的列表刷新；补充 zh-CN/en-US admin 文案。
- **Acceptance Criteria Addressed**: AC-6, AC-8
- **Test Requirements**:
  - `rubric` TR-5.1: 管理工作流完整性与反馈质量；scale 1-5；anchors 1 = 主要操作不可用，3 = 列表与部分变更可用但错误/权限/刷新不完整，5 = 全部操作顺畅、确认与反馈明确、权限控件正确、状态及时刷新；threshold >= 4；证据为组件测试与构建/浏览器验证。
  - `rule` TR-5.2: 组件测试覆盖搜索/筛选/分页、创建三类角色的可见性、启停/改角色/重置调用、自我操作禁用、409/403/`PASSWORD_CHANGE_REQUIRED` 等错误展示；测试不得只验证静态文案。
  - `rule` TR-5.3: `npm run type-check`、目标 Vitest、生产构建通过，且没有新增 ESLint 错误；中英文路由、菜单、页面和校验键值一致。
- **Notes**: 页面文件按容器/子组件拆分，避免再产生近千行单文件；遵循现有 `views/admin` 与 API 响应解包模式。

## Task 6: 首次强制改密前端引导
- **Status**: `completed`
- **Completion Evidence**:
  - TR-6.1 自评 **5/5**：真实浏览器以临时密码登录后自动到 `/change-password`；手动访问 `/user/dashboard` 被守卫送回改密页；错误/确认校验、改密后自动重新登录、标记清除并进入 `/user/dashboard` 均通过。页面提供明确说明、错误 role=alert、表单 label、密码 autocomplete 和退出入口；未单独做读屏/移动端人工辅助技术审计。
  - TR-6.2：`ForceChangePasswordPage.test.ts`、`router/guard.test.ts`、`api/request.interceptors.test.ts` 覆盖角色路由、强制标记、403 `PASSWORD_CHANGE_REQUIRED` 处理与无循环跳转；`auth.test.ts` 新增 `mergeProfile` 同步强制标记且不覆盖已验证角色。
  - TR-6.3：前端全量 1568 passed / 4 skipped，包含既有登录/注册/路由测试；持久化仅保存用户资料布尔标记，不保存明文密码。refresh 响应保持既有 `access_token/token_type` 最小契约，不回传 user；profile 合并用于资料更新时同步状态。
- **Priority**: high
- **Depends On**: Task 2
- **Description**:
  - auth store 保存并规范化 `must_change_password`；登录响应、profile 刷新与改密成功后同步该状态，不在 localStorage 持久化安全敏感临时密码。
  - 新增/复用独立改密页与路由：登录后必须改密用户进入该页，路由守卫阻止访问其他业务页面，改密成功清除状态并按角色首页跳转；登出可用。
  - API 层统一处理 `PASSWORD_CHANGE_REQUIRED`：清理当前页面状态并跳转改密页，避免全局静默失败或死循环；提供密码强度/确认密码校验、加载与错误反馈。
  - 补齐中英文案、表单标签、键盘操作与基础响应式布局。
- **Acceptance Criteria Addressed**: AC-7, AC-8
- **Test Requirements**:
  - `rubric` TR-6.1: 首次改密引导、可访问性与双语质量；scale 1-5；anchors 1 = 被阻塞且无下一步，3 = 可改密但守卫/校验/语言有缺口，5 = 登录、手动 URL、过期 access、改密成功、登出全路径明确且可操作；threshold >= 4；证据为守卫/组件测试和构建结果。
  - `rule` TR-6.2: 守卫测试覆盖必须改密用户访问管理/咨询/普通用户路由被重定向、改密页与登出白名单、改密后按角色跳转；API 错误处理测试覆盖 `PASSWORD_CHANGE_REQUIRED` 且不形成重定向循环。
  - `rule` TR-6.3: 普通无需改密用户、匿名登录/注册流程和既有路由守卫测试保持通过；auth 状态不持久化明文密码。
- **Notes**: 前端限制只是体验层，Task 2 的后端限制才是安全边界。

## Task 7: 契约同步、全量回归与交付记录
- **Status**: `completed`
- **Completion Evidence**:
  - TR-7.1：`scripts/export_openapi.py` 退出码 0，导出 192 paths / 147 components；仅新增 4 个账号路径（5 个操作）、相关 schema 和登录/Profile 的 `must_change_password` 字段，无删除路径/schema。`pytest tests/contract/test_api_contract.py -o addopts= --no-cov -p no:xdist`：**214 passed**，全端点 Schemathesis 校验通过。
  - TR-7.2：Review Cycle 1 前的账号、旧 token、refresh、租户与异常棘轮组合 **47 passed**；Task 17 前一阶段账号文件为 **20 passed**；Task 17 补齐 AC-1/2 后为 **24 passed**；Task 19 新增 transient/missing 等锁后重载回归后为 26 passed；Task 20 将弱竞态测试重构为 2 个独立连接场景后，当前账号文件最终为 **27 passed**，组合回归以最终交付记录为准。`ruff check app alembic/versions/s3b4c5d6e7f8... tests/api/test_account_lifecycle.py` 通过；`git diff --check` 通过。
  - 后端全量历史日志：`backend-full.log` 为修复前 9 failed/7683 passed；`backend-full-final.log` 对应下列 5 failed/7758 passed，二者不可混用。该次从仓库根目录运行（`-n 2 --dist loadfile --maxfail=15 -p no:schemathesis`）真实结果：**5 failed, 7758 passed, 21 skipped, 4 errors**。4 errors 均为禁用 Schemathesis 后 `case` fixture 缺失；`silences.py` 两个 FileNotFound 在 `backend/` 下串行复跑通过；scaler 失败串行复跑通过；异常计数已按同一 AST 分类器更新后通过。剩余预测失败 `test_prediction_response_has_required_fields` 在干净 HEAD `03cc528` worktree、复用同一 `MODEL_DIR=E:\code\bysj\backend\models` 时同样失败，证明非本功能引入。
  - **2026-12-09 最终完整契约**：启动仅绑定 `127.0.0.1:6379` 的临时 Redis 后串行执行完整 `tests/contract/`。Task 20 测试重构后的最终运行使用独立 `test_contract_cycle8.db`，退出码 0：**284 passed / 0 failed**（46.65s），日志 `backend-contract-full-cycle8-20261209.log`；此前修复后的 57.47s 运行日志 `backend-contract-full-final-20261209.log` 也保留。原预测 `risk_level=null` 断言已按三态语义修复，创建账号契约暴露的 transient actor 500 及竞态证据问题见 Task 19/20。两次临时 Redis 与独立数据库均已清理。
  - 完整 `tests/contract/`（启用插件、串行）：此前历史结果 **283 passed, 1 failed**；当时唯一失败为上述基线预测字段测试，未删除/跳过/放宽。它属于既有预测响应/模型制品问题，不影响全端点 OpenAPI 契约通过；未在本任务中修复或隐瞒。Review 后 `test_api_contract.py` 单独复跑两次均为 **214 passed**。最终一次启用插件的后端全量在约 8% 处被 pytest-timeout 中止，栈停在 Schemathesis `case.call()`，无 failed/passed 汇总；另一次 xdist 在 28% 因 worker 中断触发 Schemathesis `workeroutput` 内部错误（2321 passed, 1 failed）。两次均不作为全量结果。随后完整 `tests/contract/` 单独串行复跑再次在 59 个点后被 300s 超时中止，栈仍为 `test_api_contract` 的 `case.call()`，stderr 持续出现模型训练任务连接 localhost:6379/Celery 重试；该目录本次无最终计数。当时可复核的稳定证据是 `test_api_contract.py` 单独运行 **214 passed**，以及历史完整目录 **283 passed/1 failed**；该“未声称完整目录全绿”仅适用于 2026-12-09 最终修复前，当前以 **284 passed / 0 failed** 的完整目录运行为准。
  - Cycle 6 最终非契约全量：先在与独立 reviewer 并行 pytest 的共享 `test_app_main.db` 上得到 **1 failed / 7702 passed / 21 skipped / 1 error**；两个 no-such-table 节点在无其他 pytest 并发后串行复跑 **2 passed**。随后使用独立 `TEST_DATABASE_URL=sqlite+aiosqlite:///./test_app_cycle6_isolated.db`、无其他 pytest 进程，执行同一 `--ignore=tests/contract -q --tb=short --maxfail=15 --no-cov -p no:xdist` 命令，退出码 0，最终 **7704 passed / 21 skipped / 0 failed / 0 error**（1106.32s）。日志为 `backend-noncontract-cycle6-isolated.log`；并行运行日志 `backend-noncontract-cycle6.log` 保留用于说明测试库干扰，不与最终计数混用。该结果不含 `tests/contract/`，且早于 Task 19/20 的账号测试增补与重构；契约历史证据为 `test_api_contract.py` **214 passed** 及当时完整目录 **283 passed / 1 failed**，当前最终结果以上述 **284 passed** 为准。
  - 前端：早期全量为 **129 files / 1568 passed / 4 skipped**。Review 修复后默认并发全量出现 `UserReportsPage.nullable` 30s 超时（其余 128 files 通过），该文件单独 **8 passed**；以 `vitest run --maxWorkers=2` 复跑最终 **129 files / 1572 passed / 4 skipped**，退出码 0。最终 typecheck、生产 build、变更文件 ESLint 均通过。
  - 迁移：最小 r2 users 历史结构上 `stamp r2a3b4c5d6e7 → upgrade head` 通过，存量行 `(must_change_password, token_version)=(0,0)` 且两列 NOT NULL；`downgrade r2a3b4c5d6e7` 后两列删除。完整历史空库链有既有 SQLite/PG 基线与非 batch 约束迁移问题，未重建。
  - TR-7.3：`CHANGELOG.md` 已按 Unreleased 惯例追加；README 路由/文件/服务规模按实测更新；`docs/P2_11_ROUND11_AUDIT.md` 追加真实异常计数。临时浏览器/PG/迁移库和一次性脚本已删除或移出工作区；`docs/onboarding/` 未读取、未修改、未纳入。无 git commit。
- **Priority**: medium
- **Depends On**: Task 5, Task 6
- **Description**:
  - 重新生成并审查 OpenAPI 快照，确保仅包含本次预期的新端点/schema/字段；检查契约鉴权测试夹具仍针对真实目标端点。
  - 运行后端目标测试、相关 auth/RBAC/租户/WS 回归、前端目标测试与全量可行检查；随后运行后端全量测试或现有标准回归命令，记录真实计数与失败。
  - 更新必要的接口文档/变更记录（仅在仓库已有对应惯例文件中追加，不新建额外报告文档），汇总迁移、回滚、配置和运营交付注意事项。
  - 检查工作区 diff，确认没有临时密码、真实邮箱、本地数据库、日志或无关文件被纳入。
- **Acceptance Criteria Addressed**: AC-1, AC-2, AC-3, AC-4, AC-5, AC-8
- **Test Requirements**:
  - `rule` TR-7.1: `backend/tests/contract/openapi.json` 与应用实际 schema 一致，契约测试通过；新增端点均声明鉴权与正确响应模型。
  - `rule` TR-7.2: 所有新增/修改测试通过，后端全量测试与前端全量测试/类型检查/构建的命令、退出码和计数被如实记录；既有测试未被删除、跳过或放宽。
  - `rule` TR-7.3: 最终 diff 仅包含本功能及必要契约/迁移/变更记录，不含凭据、临时脚本产物或无关 `docs/onboarding/` 改动。
- **Notes**: 已知工作区有未跟踪 `docs/onboarding/`，不属于本任务，保持不动；已知历史全量测试偶发问题必须单独取证，不得一概归因于环境。

## Task 8: 撤销已建立 WebSocket 会话（Review Cycle 1-1）
- **Status**: `completed`
- **Completion Evidence**: `ConnectionManager.revoke_user_connections()` 在提交后发送 `session_revoked` 并关闭目标用户所有本地连接，同时复用 `ws:user:{id}` pub/sub 通知其他节点；WebSocket 循环按 `websocket_auth_recheck_interval_seconds`（默认 30s，且不超过 idle timeout）独立于消息流量复核 status/version/must_change_password，漏播或 Redis 故障时兜底。自助改密、邮件验证码/令牌重置成功提交后也调用通知。`test_admin_mutations_revoke_existing_websocket[status/role/reset]` 使用真实握手验证通知、随后 receive 抛出 `WebSocketDisconnect(code=4001)` 及其他用户 ping/pong 不受影响；`tests/api/test_account_lifecycle.py + test_websocket*.py + unit/test_websocket_auth.py` 在该阶段 **44 passed**，Ruff 通过。
- **Priority**: high
- **Depends On**: Task 4
- **Description**: 停用、角色调整、重置密码和自助改密后，不仅拒绝新握手，还要关闭该用户现有连接；多 worker/Redis 可用时通过现有 pub/sub 传播，不可用时明确单进程限制或采用可执行的本地连接注册表清理。增加已连接 socket 的撤销测试，覆盖三类管理员变更。
- **Acceptance Criteria Addressed**: AC-2, AC-4
- **Test Requirements**: `rule` TR-8.1: 变更提交后既有 WebSocket 收到关闭/撤销事件，后续消息不再被授权处理；`rule` TR-8.2: 不影响其他用户连接，测试不依赖真实外部 Redis。

## Task 9: 修复创建账号跨记录双冲突 500（Review Cycle 1-2）
- **Status**: `completed`
- **Completion Evidence**: 冲突查询增加 `.limit(1)`，username 与 email_hash OR 命中不同记录时不再触发 `MultipleResultsFound`。`test_create_with_two_distinct_conflicts_returns_409` 断言 409 `ACCOUNT_ALREADY_EXISTS` 且用户总数不变；账号文件 **19 passed**。
- **Priority**: high
- **Depends On**: Task 3
- **Description**: 用户名与邮箱分别命中不同已有记录时，存在性查询只能取一个标识，不得因 `scalar_one_or_none()` 多行抛异常；仍返回 409 `ACCOUNT_ALREADY_EXISTS`。补双记录冲突测试。
- **Acceptance Criteria Addressed**: AC-3
- **Test Requirements**: `rule` TR-9.1: 同一创建请求同时冲突两个不同账号的 username/email 时返回 409，不产生新用户/资料/审计。

## Task 10: 422 敏感字段输入脱敏（Review Cycle 1-3）
- **Status**: `completed`
- **Completion Evidence**: RequestValidationError 对 loc 中 password/new_password/old_password/current_password/confirm_password/password_confirm/token/access_token/refresh_token 以及 `json_invalid` 始终删除 `input` 和 `ctx`；其他字段及生产环境既有脱敏策略不变。`test_password_validation_errors_never_echo_secret` 覆盖管理员创建、管理员重置和自助改密，断言超长明文、旧密码和 password_hash 均不出现在响应中。相关异常响应测试与 Ruff 通过。
- **Priority**: high
- **Depends On**: Task 7
- **Description**: 异常响应中所有 password/new_password/old_password/confirm_password 相关错误均移除 `input`（以及可能回显秘密的 `ctx` 值），不限于 production；保持字段定位与错误类型可供前端展示。补开发/测试环境下管理员创建、重置和自助改密 422 响应不含明文的回归测试。
- **Acceptance Criteria Addressed**: AC-5
- **Test Requirements**: `rule` TR-10.1: 三类密码请求触发 422 后，响应正文不包含提交的明文，也不包含 password_hash/token；非敏感字段错误细节保留。

## Task 11: 改密成功但自动重登失败的恢复入口（Review Cycle 1-4）
- **Status**: `completed`
- **Completion Evidence**: 改密成功后立即进入 completed 状态、禁用输入与提交、清空表单内存密码，自动登录失败时显示“前往登录页重新登录”；按钮调用 auth.logout 清理旧会话并跳转 `/login`，logout 失败也由 finally 保证导航。中英文案同步。`ForceChangePasswordPage.test.ts` **4 passed**，新增用例验证 429 后不会重复改密、清理表单、调用 logout 并跳转；typecheck/build/ESLint 通过。
- **Priority**: medium
- **Depends On**: Task 6
- **Description**: 改密成功后锁定旧密码表单，显示明确成功但需重新登录的状态，提供“前往登录”按钮并清理本地认证状态；避免再次提交已失效旧密码。补组件测试。
- **Acceptance Criteria Addressed**: AC-7
- **Test Requirements**: `rule` TR-11.1: 自动重登 reject 后不重复调用改密接口，点击前往登录进入 `/login`，本地无旧 token/用户；`rule` TR-11.2: 重登成功主路径仍通过。

## Task 12: 纠正并补齐 Review 证据（Review Cycle 1-5）
- **Status**: `completed`
- **Completion Evidence**:
  - 前端 `AdminAccountsPage.test.ts` 现有 **8 tests**：列表成功/待改密、筛选、自我操作拦截、启停确认与刷新、角色成功及 409 最后管理员文案、列表 403/429、操作 409/401、super_admin 创建范围；`AccountDialogs.test.ts` **3 tests** 覆盖创建/重置冲突与校验。三个相关前端文件合计 **15 passed**。没有声称覆盖未编写的网络超时用例。
  - 最后管理员真实覆盖为：`test_self_and_last_admin_protection` 覆盖自我停用/降级/重置、第二个 active 管理员存在时合法降级，以及直接调用 `_assert_not_last_active_admin(super_admin)` 的最后管理员分支。角色矩阵决定另一 super_admin 不可被任何合法操作者停用/降级，super_admin 也不能自我操作；因此未伪造“两个 super_admin 互相操作”的 API 并发测试。PostgreSQL 双会话证据仅覆盖合法的 actor 降权等待与两个合法普通用户并发更新。
  - 额外关闭交接中的在途 actor 版本窗口：`_lock_and_reload` 从 `request.state.token_payload.ver` 取鉴权版本，锁后与 actor 当前版本比较，变化返回 401 `ACCOUNT_SESSION_STALE`；`test_lock_recheck_rejects_actor_version_changed_while_waiting` 覆盖。
  - 异常分类文档已按同一 AST 口径追加 `other_raise=396`，闸门复跑通过。
- **Priority**: medium
- **Depends On**: Task 4, Task 5
- **Description**: 不扩大功能范围，补齐管理员页 403/409/限流等实际错误展示测试，或把 Task 5 证据改成实际覆盖项；为最后管理员分支补可执行的锁后/并发边界测试，或明确只覆盖私有不变量。持久化可复核的最终测试输出位置，修正不准确的“全部覆盖”表述。
- **Acceptance Criteria Addressed**: AC-3, AC-6, AC-8
- **Test Requirements**: `rule` TR-12.1: tasks.md 每项覆盖声明都能对应到真实测试节点和断言；`rule` TR-12.2: 最终新增/修改测试全部通过，证据包含命令、退出码和计数。

## Task 13: 递归清理整个校验请求体中的秘密（Review Cycle 2-1）
- **Status**: `completed`
- **Completion Evidence**: 422 对非敏感 loc 的 input/ctx 也递归遍历 dict/list，将 password 各变体、token/reset_token、verification_code、secret/api_key 等键替换为 `[REDACTED]`；敏感 loc 与 `json_invalid` 继续整体删除 input/ctx。`test_validation_missing_other_field_does_not_echo_whole_secret_body` 通过真实路由覆盖创建账号缺 email、登录缺 username、重置缺 email 以及验证码格式错误，断言密码/reset_token/verification_code 均不出现且 username loc 保留；`test_password_validation_errors_never_echo_secret` 继续覆盖敏感字段自身错误。账号文件 **20 passed**，相关异常/认证组合 **88 passed**，Ruff 通过。
- **Priority**: high
- **Depends On**: Task 10
- **Description**: 422 `missing` 等错误的 input 可能是整个对象，不能只按错误 loc 判断。对所有 input/ctx 映射或列表递归删除 password 变体、reset_token、verification_code、access/refresh token、secret 等敏感键；敏感 loc 和 json_invalid 继续整体移除 input/ctx。补“缺 email/username 但同包含密码/token”及验证码/reset_token 格式错误实测。
- **Acceptance Criteria Addressed**: AC-5
- **Test Requirements**: `rule` TR-13.1: 管理员创建、登录、忘记密码/重置等请求在缺另一字段或敏感字段格式错误时，响应不包含任何提交的密码、重置 token、验证码；普通字段错误定位保留。

## Task 14: 强制改密页所有退出路径均可恢复（Review Cycle 2-2）
- **Status**: `completed`
- **Completion Evidence**: 主恢复按钮与底部 logout 均 catch 登出请求错误、在 finally 清空表单并 `router.replace('/login')`，不会向上抛出未处理 rejection；auth store 自身 finally 已清 token/user。组件新增 logout reject 用例并验证仍跳转，ForceChangePasswordPage **5 passed**；三个相关前端文件合计 **16 passed**。
- **Priority**: medium
- **Depends On**: Task 11
- **Description**: 底部独立 logout 与主恢复按钮一样，即使 auth.logout reject 也必须在 finally 中跳转 `/login`；补 logout 失败组件测试。
- **Acceptance Criteria Addressed**: AC-7
- **Test Requirements**: `rule` TR-14.1: logout mock reject 后仍调用 router.replace('/login')，不会停留在受限页。

## Task 15: 清理 Review Cycle 2 的证据表述（Review Cycle 2-3）
- **Status**: `completed`
- **Completion Evidence**: Task 7 旧 13 计数已标明为 Cycle 1 前历史值，当时账号实测 20（Task 17 后为 24）；Task 5 旧 6/9 计数已标明时间点；TR-4.5 与 Task 4 明确管理员集合锁、事务内计数和真实测试边界，不再声称非法 super_admin 互操并发；WS 证据改为实际 `WebSocketDisconnect(code=4001)` 断言。最终数字仍会在交付前复跑并追加，避免把不同阶段计数混为“最终”。
- **Priority**: medium
- **Depends On**: Task 4, Task 12
- **Description**: 更新 tasks.md 中过时的 13/6/9 项计数；将 TR-4.5 明确为“管理员集合锁 + 最后管理员不变量测试 + 角色矩阵可达性证明”，不得声称存在不可能的 super_admin 互相操作并发测试；WS 证据以实际 close/4001 断言为准。
- **Acceptance Criteria Addressed**: AC-3, AC-8
- **Test Requirements**: `rule` TR-15.1: 所有“最终/覆盖/并发”措辞与真实测试节点一致，计数可由当前 pytest/vitest 输出复核。

## Task 16: 校验错误仅返回安全元数据（Review Cycle 3-1）
- **Status**: `completed`
- **Completion Evidence**: 删除敏感字段黑名单及 input/ctx 反射，所有环境的 RequestValidationError 仅序列化 `type/loc/msg`，从机制上覆盖未知字段、password_hash、驼峰命名、嵌套对象及 ctx 原始值；生产环境不再需要单独删除 input/url。`test_validation_missing_other_field_does_not_echo_whole_secret_body` 新增 password_hash/newPassword/resetToken/verificationCode/accessToken/refreshToken/clientSecret/任意嵌套字段统一唯一秘密值，响应断言全部不出现且错误键集合仅为 type/loc/msg。账号、异常响应与认证组合 **74 passed**，Ruff 通过。
- **Priority**: high
- **Depends On**: Task 13
- **Description**: 第三轮实测证明任何基于字段名的黑名单都无法保证请求体整体回显安全；改为不返回 input/ctx，同时保留前端所需的 loc/type/msg。
- **Acceptance Criteria Addressed**: AC-5
- **Test Requirements**: `rule` TR-16.1: 任意额外字段（含哈希、驼峰 token、嵌套未知键）与密码/token 一同提交触发 422 时均不反射；普通字段 loc/type/msg 保留，既有异常/认证测试通过。

## Task 17: 补齐 AC-1/2 的直接 API 验收证据（Review Cycle 4-1）
- **Status**: `completed`
- **Completion Evidence**: `test_every_account_endpoint_enforces_role_and_target_matrix` 对 user/counselor/admin/super_admin 调用者直接请求五端点：创建覆盖四种请求角色（非管理员在依赖层统一 403；管理员创建 admin 403；super_admin 请求值 422），状态/角色/重置覆盖 user/counselor/admin/super_admin 目标共 48 组，矩阵中的 super_admin/同级 admin 越权为 404、合法操作 200；自我保护 409 由 `test_self_and_last_admin_protection` 单独构造并断言；跨租户 admin 伪造 X-Tenant-ID=1 时五端点均 403，平台 admin 对其他租户三个变更目标均 404。`test_account_list_pagination_bounds_empty_and_deleted_exclusion` 覆盖默认 20、第二页无重叠、100 上限、101 返回 422、空结果结构和 deleted 排除；`test_account_list_profile_queries_are_constant_time` 监听实际连接，比较 page_size=1 与 20 的 SELECT 总数相同，证明无逐资料 N+1；`test_create_account_rejects_weak_password_and_created_user_can_login` 覆盖弱密码 422 不回显、创建后真实登录且 must_change_password=true、业务 API 403。完整账号文件 **24 passed**，Ruff 通过。
- **Priority**: high
- **Depends On**: Task 3, Task 4
- **Description**: 第四轮确认实现可用但测试证据未达到已批准 AC：逐端点覆盖普通用户/咨询师/admin/super_admin 及 user/counselor/admin/super_admin/跨租户目标；补默认/最大分页、无结果、deleted 排除、资料批量查询无 N+1、弱密码拒绝、新建账号临时密码真实登录。不得通过收窄 AC 或删除断言解决。
- **Acceptance Criteria Addressed**: AC-1, AC-2, AC-8
- **Test Requirements**: `rule` TR-17.1: 五个端点在每种调用角色下均有真实 HTTP 状态断言，目标操作覆盖各目标角色和跨租户；`rule` TR-17.2: AC-1 Pass Condition 的每个细分项均有具名断言并通过。

## Task 19: 修复完整契约暴露的预测空等级与 transient actor 重载（Review Cycle 6 后）
- **Status**: `completed`
- **Completion Evidence**:
  - 原 `test_prediction_response_has_required_fields` 的 `risk_level=None` 已用真实模型复现：输入 `I feel happy` 的概率 0.3341，`text_decision_state=suspect`、`requires_human_review=true`、原因 `text_suspect_probability`。该可空语义由 `52c4616` 引入；API 保留 null，持久化由 `persistent_text_risk_level()` 保守升级，相关文本融合测试通过。
  - `test_other_predictions.py` 现仅允许文本端点返回 null：普通未判定必须是 suspect + 人工复核 + 原因列表；第三人称转述必须有 `third_person_matches`；其他模态仍要求 int/str。`test_model_predict.py` 增加第三人称 null 的确定性 API 参数，并断言三种场景响应均保留原始等级。预测契约、模型 API、文本融合和危机识别最终 **89 passed**；Schemathesis 文本节点 **1 passed**。OpenAPI 当前应用与快照 **192 paths / 147 schemas 完全一致**。
  - 完整契约随后暴露 `POST /api/v1/admin/accounts` 的 `InvalidRequestError: Instance '<User ...>' is not persistent within this Session`。根因是契约鉴权 override 构造未入库的 `User(id=3, role=admin)`，而 `_lock_and_reload()` 直接 `refresh(actor)`。服务改为锁后按 actor/target ID 批量重读并 `populate_existing=True`，返回实际受管对象；actor 不存在返回 401 `ACCOUNT_SESSION_STALE`，target 不存在返回 404。不会 merge 临时对象，也不跳过版本/权限检查。
  - 新增 transient 身份不合并、missing actor 401 两个回归；当时将原版本竞态测试改为同 Session 预写版本 1，该证据被 Cycle 7 判定不足以证明锁后重读，已由 Task 20 的独立连接外部变更测试取代。Task 19 阶段账号文件曾为 **26 passed**，Ruff 通过；5 个账号 Schemathesis 节点 **5 passed**。
  - 临时 Redis 可用后，完整 `tests/contract/` 最终 **284 passed / 0 failed**，日志 `backend-contract-full-final-20261209.log`；Redis 容器与隔离 SQLite 已清理。非契约全量最后一次完整运行仍为 Task 7 的 **7704 passed / 21 skipped**，其时尚未新增本任务两个测试，未虚构新的全量总数。
- **Priority**: high
- **Depends On**: Task 7, Task 18
- **Description**: 同步旧预测契约到有意的文本三态 null 语义；修复锁后重载对非持久化鉴权身份的 ORM 异常，同时保持真实 JWT 的锁后授权和版本竞态保护。不得通过无条件接受 null、merge 临时高权限对象或跳过 actor 重查解决。
- **Acceptance Criteria Addressed**: AC-1, AC-3, AC-8
- **Test Requirements**: `rule` TR-19.1: 只有符合 suspect/第三人称条件的文本响应允许 null，其他模态和非法空值仍失败；`rule` TR-19.2: transient/missing actor 不产生 500、不覆盖数据库角色，真实版本竞态仍返回 401；`rule` TR-19.3: 完整 `tests/contract/` 在 Redis 与独立测试库可用时取得全绿汇总。

## Task 18: 修复最终全量暴露的 WS 审计锚点与 #35 计数（Review Cycle 5 后）
- **Status**: `completed`
- **Completion Evidence**:
  - 最终非契约全量（`pytest --ignore=tests/contract -q --tb=short --maxfail=15 --no-cov -p no:xdist`）真实结果为 **2 failed / 7702 passed / 21 skipped**。两项均由本功能的 WS 重构/新增异常路径触发，未归为既有基线。
  - `test_declined_v_type_witnesses`：统一 `finally` 后，`websocket.runtime.error` 的 except body 失去既有 `disconnect` 见证。已恢复异常分支内显式 `disconnect`，`finally` 继续幂等兜底；未额外改变关闭码，也未删除或放宽断言。
  - `test_batch6_bucket_counts_pinned`：重跑 `scan_p2_35_batch6.py` / `classify_p2_35_batch6.py` 并逐条核对 HEAD 差异。候选总数 348→354，新增 6 条进入扫描口径的候选：正常断线、接收超时、定期 DB 复核失败、撤销通知发送失败、撤销关闭失败、提交后会话撤销通知失败。其中正常断线/超时 handler 原已存在，但重构后的 `pass`/`continue` 使其新符合静默候选条件；其余四个是新增异常路径。正常断线/超时以两条窄规则分别归 C/R（全量模拟确认仅改变这两条候选的历史粗判）；DB 复核失败接 `core.ws.auth_recheck_db_failed` 归 W；其余三个通知/清理失败按 X 留档。最终 **W112 / X122 / G8 / C8 / R4**，其余桶不变。审计附录与 README 当前快照已同步，历史轮次计数保持原样。
  - 两个目标闸门、README 数字核对共 **13 passed**；账号生命周期、三个 WebSocket 测试文件及异常分类计数闸门共 **50 passed**；最小清理形状复跑账号+WS+V/G 闸门共 **51 passed**，异常分类计数另行通过。相关 Ruff 与 `git diff --check` 通过。
  - 独立 SQLite 测试库、无其他 pytest 并发的最终非契约全量 **7704 passed / 21 skipped / 0 failed / 0 error**，详见 Task 7 与 `backend-noncontract-cycle6-isolated.log`。Cycle 6 独立 Review PASS，无 actionable finding；本次隔离库已删除。
- **Priority**: high
- **Depends On**: Task 8, Task 17
- **Description**: 恢复异常路径对客户端可见的关闭/清理语义；按真实动作而非函数级粗判处理新增 #35 候选，并同步扫描产物、固定计数和审计文档。不得直接把 G=8/X=119 改成观察值或绕过扫描器。
- **Acceptance Criteria Addressed**: AC-4, AC-8
- **Test Requirements**: `rule` TR-18.1: V 型见证与桶计数闸门在当前 AST/产物上通过；`rule` TR-18.2: 账号、WS 和异常分类回归通过，重复 disconnect 不导致负指标或清理异常。

## Task 20: 用独立连接证明锁后重读竞态测试有效（Review Cycle 7-1）
- **Status**: `completed`
- **Completion Evidence**:
  - 新参数化测试使用 `tmp_path` 文件 SQLite、两个独立 AsyncSession/NullPool 连接；在 `_get_target` 初查之后、no-op 状态判断之前拦截管理员集合 UPDATE，由另一 Session 提交外部变更。主 Session 在外部提交前结束只读事务并保留旧对象（`expire_on_commit=False`），避免把 SQLite `BUSY_SNAPSHOT` 误当竞态结果。
  - 版本场景仅外部提升 `token_version=1`，请求 ver=0，期望 401 `ACCOUNT_SESSION_STALE`；降权场景仅外部 admin→user，版本保持 0，期望 404 `ACCOUNT_NOT_FOUND`。两者目标初始均为 inactive，若未重读 actor 就会错误 no-op 成功；最终均断言目标仍 inactive 且无 `admin_account_%` 审计。
  - **变异验证**：两次临时删除 `.execution_options(populate_existing=True)`，两个节点均以 `DID NOT RAISE` 失败；第一次降权与版本同时修改导致 401 遮蔽角色检查，已拆开后重新验证，最终两个场景都独立失败。恢复实现后完整账号文件 **27 passed**，Ruff 与 `git diff --check` 通过。
  - 该测试证明“初查后外部变更 + 旧身份映射必须强制覆盖”，不冒充 PostgreSQL 真实锁等待；PG 双会话锁等待证据仍按 Task 7 单独披露。reviewer 的 `test_review_cycle7.db` 已删除。
- **Priority**: high
- **Depends On**: Task 19
- **Description**:
  - 替换“调用前直接修改同一 actor”的弱版本竞态证据：使用文件 SQLite、两个独立 AsyncSession/连接，在初始目标检查后、加锁重读前由外部 Session 提交 token_version 提升或 admin→user 降权。
  - 覆盖 no-op 状态变更：目标本来 inactive，外部降权后仍必须在锁后返回 404，不得因状态相同提前成功；版本变化返回 401。断言目标未改变、无管理审计写入。
  - 通过临时移除 `populate_existing=True` 的变异运行确认新测试失败，再恢复实现；同步修正 Task 19 证据措辞，不把同 Session 预写称为真实锁等待。
- **Acceptance Criteria Addressed**: AC-3, AC-8
- **Test Requirements**: `rule` TR-20.1: 两个外部提交场景均由独立连接触发，主 Session 保留旧身份，当前实现返回 401/404 且无写入；`rule` TR-20.2: 移除 `populate_existing` 后两个测试均失败，恢复后通过，账号全文件与 Ruff 通过。
