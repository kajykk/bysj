# 变更日志

本文件记录项目的显著变更。

格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/)，
并遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

> **纪事说明**：本仓库以里程碑方式聚合记录，所有日期均取自 git 提交历史
> （`git log --date=short`），非发布日历。当前版本号唯一权威源为
> `backend/app/core/config.py`（`app_version` 与 `RELEASE_CODENAME`）。

## [Unreleased]

### 2026-12-18 · M1 合并（`feat/m1-integration` `200692e`）：文档口径统一与已知限制汇总

- **文档索引**：更正 `docs/README.md` §4 的过程文档计数——`docs/` 根目录实际 **73 个 md**（`git -c core.quotepath=false ls-tree --name-only HEAD docs/ | grep -c '\.md$'`；默认 `core.quotepath` 下 8 个中文文件名带引号转义，粗筛会误得 65 个），其中 53 个属过程性文档、20 个属现状层入口；`P2_*_AUDIT.md` 为 21 个、`*_PROMPT.md` 为 10 个。§5 的 `BASELINE.md` 标注为**当前树未提供**，历史基线指向归档件。
- **断链修复**：`BASELINE.md`、`ops/CANARY_RELEASE_RUNBOOK.md` 的部署/应急手册、`ops/README.md` 的回滚计划、`ops/secrets-rotation-sop.md` 与 `security/dependency-scan.md` 的基线计划、`architecture.md` 与 `architecture/c4-component.md` 的 `middleware/` 目录、`test-overview.md` 的测试报告产物链接，均改为实际存在的文件或“运行期生成/未提供”的明确标注。核实 `backend/app/monitoring/` **存在**（7 个模块），实际缺失的是 `backend/app/middleware/`；中间件实现位于 `app/core/middlewares.py`（4 个 ASGI 中间件）。
- **测试总览**：重写 `docs/test-overview.md`，按当前事实记录 438 个后端 `test_*.py`、133 个前端 `*.test.ts`、13 个 Playwright `*.spec.ts`、契约快照 196 paths / 147 schemas，并新增 M1 的 R01–R10 测试对照表与“未验证/限制”章节。
- **模型指标口径**：`backend/models/MODEL_REGISTRY.md` 新增 §1.1，明确 `F1=0.8589 / AUC=0.9131`（当前 v1.23 内部测试，n=4,318，`current_models_metrics.json` 可复算）与 `F1=0.8955 / AUC=0.9174`（P2-R15 在 `f1c4b4e` 的 Mendeley PHQ-9 口径，当前仓库无可复算产物）来自不同数据与切分，**不强行统一**；`docs/planning/P2_R15_CLINICAL_READINESS.md` §3.1 与 `docs/DEMO_CHECKLIST.md` 同步标注。
- **数字自检**：`check_portfolio_numbers.py` 复跑后由 4/21 不一致修至 **21/21 一致**。按脚本现场复算更新 `README.md`：REST 端点 212→**216**（M1 新增 4 条 Excel 异步导出路径，OpenAPI 192→196 paths）、业务服务文件 70→**71**（新增 `services/account_invariants.py`）、核心模块文件 81→**83**；表数 39、ML 模块 29、API 路由文件 50、compose 服务 9 不变。
- **M1 未验证项汇总（与既有条目一致，不重复计数）**：
  - **PG15 未实跑**：`migration-tests.yml` 新增 PostgreSQL 15.12 job，但本机无 PG15/Docker，仅以 PGlite（PG 19 内核）与 SQLite 验证；PG 上 `init_db.py` 全流程未跑通。
  - **torch/transformers 等 ML 用例未执行**：最小依赖环境缺 `torch`/`transformers`，`tests/api + tests/services + tests/unit + tests/ml` 有 6 例既有实验训练/评估用例失败，`tests/gates` 另有 3 例因缺 `torch`/`asyncpg` 失败。
  - **contract 未运行**：缺 `schemathesis` 与 Redis 环境，仅同步 `openapi.json` 快照（196 paths / 147 schemas），未执行 `tests/contract/`。
  - **CI 待确认**：上述 PG15 job 与 M1 全量流水线尚未在远端 CI 实跑确认；`tests/gates` 记录为 228P/5F（P1 运行）与 229P/4F（P0 运行）两次结果，其中 #34/#35 为审计文档计数棘轮基线偏移，按纪律**未放宽断言、未改历史审计数字**。现场复算依据：`#34` 用 `TestP234RaiseClassificationSynced._classify()` 同口径，基线 `def1c84` 为 `HTTPException=227 / ServiceError=40 / other_raise=403`，M1 为 `231 / 40 / 406`，而 `P2_11_ROUND11_AUDIT.md` 最后登记为 `225 / 40 / 396`；`#35` 用 `scan_p2_35_batch6.py` + `classify_p2_35_batch6.py` 同口径，基线为 `X=125 / D=24 / V=2 / 总 358`，M1 为 `X=127 / D=24 / V=3 / 总 361`，闸门钉的是 `X=122 / V=2 / D=23 / 总 354`。
  - **M1 前端缺测试读数**：P0/P1 前端合并未在 CHANGELOG 记录 vitest/typecheck/e2e 结果；最近全量为 2026-12-06 的 129 files / 1572 passed / 4 skipped（早于 M1），M1 分支现有 133 个前端测试文件，需 push 后以 CI 读数为准。

### 2026-12-18 · R10：Alembic 空库基线重建与回放闸门

- **一次性基线**：新增 `backend/alembic/versions/0001_baseline_schema.py`（39 张业务表、全部命名 CheckConstraint、部分唯一索引与表达式索引），由 `Base.metadata` autogenerate 后人工固定。迁移文件不 `import app.*`：`EncryptedString` 展开为等价 `sa.String(length=...)`；`server_default` 统一为 `CURRENT_TIMESTAMP`（autogenerate 原样产出的 `now()` 在 SQLite 上无此函数，插入即报 `unknown function: now()`，本地实测）。空库 `alembic upgrade head` 退出码 0，`alembic current` 与 `heads` 一致，`alembic check` 无新增操作。
- **旧链归档**：旧 22 条迁移用 `git mv` 移至 `backend/alembic/legacy_versions/`，**不加入** `version_locations`；README 记录旧 head `s3b4c5d6e7f8` → 新基线 `0001_baseline_schema` 映射与 22 条 revision 清单。
- **旧库 stamp**：新增 `backend/scripts/stamp_baseline.py`。用基线迁移文件 AST 快照做只读比对（表集合 / 关键列 / 可空性 / 索引名），缺表、缺列、基线 NOT NULL 而库可空 → 拒绝 stamp（退出码 2）并输出差异；通过后执行 `alembic stamp --purge 0001_baseline_schema`（普通 `stamp` 会先解析当前版本并因旧 revision 不在 map 中失败，实测），只改写 `alembic_version`。
- **init_db 三路径**：空库改为 `alembic upgrade head`（新库不再 `create_all`）；检测到旧 head 时退出码 2 并给出 stamp 指引，**不自动 stamp**；「有表但无 `alembic_version`」保留 `create_all + alembic stamp head` 并以 `[LEGACY FALLBACK]` 显式标注。
- **env.py**：新增 `render_item`，把自定义 `TypeDecorator` 渲染为底层实现类型，避免后续 autogenerate 产出无 import 的 `app.*` 类型引用。
- **CI**：`migration-tests.yml` 新增 PostgreSQL 15 job —— 空库 upgrade/current/heads/check、表与索引结构断言、`init_db.py` 自检、旧 head 库拒绝 `init_db` 自动升级、`stamp_baseline --dry-run`、结构漂移拒绝（退出码 2）、正式 stamp 后版本与业务行数不变。
- **测试**：`test_stab_p2_008_migration_compat.py` 的 SQLite 边界常量改为 `0001_baseline_schema`，新增 8 条基线自证用例（建表数、关键表、部分唯一索引、禁 `import app`、归档完整、单一 head）；4 个硬编码旧迁移路径的既有测试改为指向 `legacy_versions/`，断言未删除、未放宽。
- **文档**：`docs/DEPLOYMENT_GUIDE.md` 的「数据库迁移」重写为新库 / 旧库 / 回滚三条路径（生产回滚=备份恢复，`downgrade base` 仅用于空库与 CI）；`docs/onboarding/BYSJ_WALKTHROUGH.md` §7.4 同步新的 `init_db` 语义与自测问题。
- **实测**：受影响测试文件 132 passed / 7 skipped（skip 均为根 `scripts/` 未入库的既有用例）；本机 PostgreSQL 19.0 内核（PGlite，真实 wire 协议）验证空库 upgrade/check/downgrade/upgrade 回环、旧库 dry-run/拒绝漂移/stamp/行数不变；SQLite 验证 `init_db.py` 三条路径与 `alembic check`。
- **未验证/限制**：本机无 PostgreSQL 15 与 Docker，PG15 由新增 CI job 覆盖但尚未实跑；PG 上 `init_db.py` 全流程因 PGlite 单连接限制未跑通（同逻辑改用 SQLite 验证）；`/health` 本地启动返回 200 且 `database=ok`，但 `model_artifacts=degraded`（环境缺 6 个生产制品，非迁移问题）；生产备份恢复演练未执行。


### 2026-12-18 · P1：最近登录写入、GDPR 最后管理员保护、Excel 异步导出、管理端能力核对

- **R06 账号最近登录**：`AuthService.login` 在密码、`status=active`、租户未暂停三项校验全部通过后，用显式 `UPDATE users SET last_login_at=...`（naive UTC，与 `created_at/updated_at` 同口径）写入，并与 `RefreshTokenSession` 同事务提交；登录响应结构不变。密码错误、用户不存在、账号禁用、租户暂停、refresh 轮换均不写。管理员账号列表既有的 `last_login_at` 字段自此有真实数据。新增 `backend/tests/api/test_auth_last_login.py`（7 例，含正向/反向/refresh/管理员列表可见性）。
- **R07 GDPR 最后管理员保护**：新增 `backend/app/services/account_invariants.py::ensure_not_last_active_admin`（PostgreSQL 对平台管理员集合 `SELECT ... FOR UPDATE`；SQLite 用 `UPDATE users SET id=id` 取写锁后重新计数），`AdminAccountService._assert_not_last_active_admin` 改为调用共享实现（错误码/文案不变），`AnonymizeMixin.anonymize_user` 在密码确认后、任何匿名化步骤前调用同一不变量。拒绝时返回 409 `ACCOUNT_LAST_ADMIN`（"必须保留至少一个可用平台管理员"），不执行匿名化/软删除/会话撤销，写 `gdpr.account.delete_rejected` 拒绝审计（只含 operator/target/reason/result，不含密码、邮箱、手机号），成功审计不重复写。管理员端 `admin_delete_user_account` 保留"不可删除自己"前置校验，共享检查作为第二道防线。新增 `backend/tests/api/test_gdpr_last_admin.py`（5 例 + PostgreSQL 并发用例，后者在无 `BYSJ_POSTGRES_URL` 时跳过）。
- **R08 Excel 异步导出**：抽出 `_build_excel_result` 供同步/异步共用（同步端点响应、审计口径与字段全部不变）；新增 `POST /api/v1/reports/batch-export/excel/async`（`admin.predict.audit`、5/minute、任务数达 `MAX_EXCEL_JOBS=20` 返回 429）、`GET /api/v1/reports/excel/{job_id}/status`、`GET /api/v1/reports/excel/{job_id}/download`（未完成 409、他人/不存在 404）、`GET /api/v1/reports/excel/jobs`（按创建者隔离）。后台 `asyncio.create_task` + 独立 `AsyncSessionLocal`，状态 `queued→running→completed/failed`，完成写 `excel_bytes/file_size/row_count/column_count`，失败写 `error`；创建/完成/失败/下载各写审计，后台审计失败只记日志、不改变任务状态；WS 进度按 `job_type="excel"` 推送（可选通道）。取消 `tests/api/test_reports_api_extended.py::TestExcelAsyncQueue` 的 skip（10 例全部通过）。
- **R09 管理端能力核对**：`content-governance/pending` 增补 `summary`（`education_contents` 既有列，无迁移）；分页、状态、创建时间、`needs_review_reason`（风险/待审标记）与 `history/{content_id}`、`ops-dashboard/overview|review-metrics` 均已足够。`EducationContent` 无作者/来源列，补齐需数据库迁移（归属 R10 基线重建），本次不新增。
- **契约与文档**：`backend/tests/contract/openapi.json` 同步 4 条新增 Excel 异步路径（192→196 paths，组件无变化、无其它漂移）；`docs/DEPLOYMENT_GUIDE.md` 增补"报告导出任务的存储边界（单实例限制）"。
- **改动前/改动后同口径证据**：把源码改动 stash 回基线 `def1c84`、保留新增测试后运行 → `test_auth_last_login.py` 3 例失败（`last_login_at is None`）、`test_gdpr_last_admin.py` 2 例失败（最后管理员自删返回 **200** 并完成匿名化；串行第二事务未抛 `ServiceError`）、`TestExcelAsyncQueue` 10 例整类 skip；应用改动后同一批测试 **27 passed / 1 skipped**，`TestExcelAsyncQueue` **10 passed**。
- **实测**：目标回归集 `tests/api/test_auth_last_login.py`、`test_gdpr_last_admin.py`、`test_reports_api_extended.py`、`test_content_governance_api.py`、`test_ops_dashboard_api.py`、`test_admin_gdpr.py`、`test_account_lifecycle.py`、`tests/test_gdpr_pii.py`、`tests/services/test_gdpr_service.py`、`tests/services/test_excel_export_service.py` 共 **176 passed / 1 skipped**（skip 为需 `BYSJ_POSTGRES_URL` 的并发用例）；`tests/api` 全目录 **569 passed / 49 skipped / 0 failed**；`tests/gates` **228 passed / 5 failed**，与改动前基线（同为 228 passed / 5 failed）逐条一致；改动文件 ruff 0 error。
- **未验证/限制**：PostgreSQL 双会话并发的 GDPR 用例需 `BYSJ_POSTGRES_URL`，本机无 PG 实例未执行（SQLite 串行用例已通过）；`tests/contract/` 未在本机运行（缺 schemathesis 与 Redis 环境），仅同步了 OpenAPI 快照；`tests/gates` 的 5 个失败为基线存量：3 个因本机缺 torch/asyncpg 等运行时依赖，2 个为 #34/#35 审计文档计数棘轮（基线 HEAD `def1c84` 即红，本次未放宽断言、未改审计数字；本次新增 3 个后台降级 handler 使 #35 的 X +2 / V +1、#34 的 HTTPException 由 227 变 231，均已在代码注释与本条目说明）。Excel 异步任务仍为进程内存储，多实例需 Redis/对象存储。

### 2026-12-17 · M1 P0：危机分级口径统一 + 文本复核闭环 + 阈值下发 + 设置真实性 + 实验端点 403

- **R02 文本/融合危机分级统一**：`FusionPriorityEngine.apply_priority_rules` 规则 1 改为按 `critical_intent` 分流——明确危机（含时间/计划/手段/意图）才允许 4 级且 `crisis_override=True`、分数下限 90；非明确危机封顶 3 级、`crisis_override=False`、复核原因追加 `crisis_low_confidence`，分数只抬到融合 high 档（62）不进入 critical 区间；`critical_intent` 缺失时按 `requires_corroboration` 取反，两者都缺失保守取 False。文本端点顶层补充 `critical_intent` / `requires_corroboration`，融合响应与 `fusion_detail` 同步下发 `critical_intent` / `crisis_override` / `review_triggers`，消除“未 critical 却 override=True”。
- **R01 文本自评接入人工复核**：`UserDataService._save_assessment_result` 返回新建 `RiskAssessment`；`analyze_text` 先提交文本 + 评估（第一步），再创建复核任务（第二步，失败不回滚已提交数据）。复核判定复用 `/model/predict/text` 口径（`requires_human_review or review_required or crisis_override`），优先级 crisis/high/normal，`risk_report_id` 指向本次评估，复用 `ReviewService.create_review_task` 的 pending 合并与风险单调升级（新增 `last_creation_status` 区分 created/merged）。响应新增 `review_required`、`review_task_id`、`review_priority`、`review_status`；创建失败记 `services.user_data_service.review_task_create_failed` 指标与错误日志并返回 `failed`。按 D2 不新增学生端预警。
- **R03 结构化阈值单源下发**：`assess_structured` 响应新增 `thresholds`（mild/moderate/high/critical）与 `threshold_source`，正常路径透传模型结果、降级路径显式标 `fallback`、字段缺失路径同样补齐，`/api/v1/user/data/collect` 直接返回。
- **R05 预警设置真实性收敛**：新增 `EFFECTIVE_WARNING_SETTINGS` / `NOT_EFFECTIVE_WARNING_SETTINGS` 与 GET/PUT 共用的 `effective` / `not_effective_notice`；PUT 收到非生效字段（值非空）返回 409 `SETTING_NOT_EFFECTIVE`，不写设置、不写成功审计，仅记录 `update_warning_setting_rejected` 审计与拒绝日志；`threshold_level` 仍正常保存，历史 `notify_channels` / `quiet_hours_*` 仍可回显，未改表结构。
- **R04 403 回归**：新增 `/api/v1/model/experiment/{import,train,evaluate,compare}` 对普通用户与咨询师的 403 回归矩阵（权限模型未改）。
- **测试证据**：同口径基线 9 个文件（融合优先级、文本融合、用户数据 API/服务、预警设置 API、ROUND_19 闸门、复核服务、复核原因）改前 165 passed / 2 skipped → 改后 177 passed / 2 skipped；新增专用用例 22 passed（R02 分级矩阵与端点对齐、R01 复核闭环、R04 403 矩阵）；受影响回归集 276 passed / 7 skipped。目录级全量：`tests/ml + tests/unit + tests/services + tests/api` 2362 passed / 70 skipped / 6 failed（6 例均为本地最小依赖环境缺 `torch`/`transformers` 的既有实验评估/训练用例，与本次改动无关）；`tests/tasks + tests/expected_risk + tests/integration` 223 passed；相关根级测试（租户闸门、契约聚合、审计、import-linter、非有限值、融合 fire-and-forget、v1.28 回归、SSOT）223 passed（import-linter 4 contracts kept）；`tests/gates` 229 passed / 4 failed（4 例在基线 `def1c84` 独立 worktree 复跑同样失败：桶计数/审计文档既有漂移、缺 torch 的 safe_pickle 探针、batch36 运行期用例）。
- **文档**：更新 `docs/onboarding/BYSJ_WALKTHROUGH.md` §10.1（修复状态与现行口径）与 §10.2（collect 已下发阈值，前端副本待前端处理）；OpenAPI 快照经脚本重导出后无差异（响应仍为通用 `ApiResponse`，未新增 schema）。
- **未验证/限制**：R02 仅统一分级口径，未改危机关键词库、文本概率阈值与 `critical_intent` 识别算法；R01 只创建人工复核任务，不新增预警分发；R03 未删除前端并行的 `/model/predict/tabular` 调用；R05 未接线邮件/短信渠道与免打扰分发；PostgreSQL advisory lock 路径与真实 Redis 多节点未在本环境复跑（SQLite 单测覆盖）；非有限风险分仍沿用既有持久化行为，仅在复核任务创建处拒绝写入 NaN/Inf。


### 2026-12-06 · 管理员账号生命周期与临时密码闭环

- **账号管理**：新增 `/api/v1/admin/accounts` 列表、创建、启停、角色调整和重置密码端点；`admin` 管理 `user/counselor`，`super_admin` 额外管理 `admin`，两类管理员均不能操作其他 `super_admin`。列表分页/筛选/邮箱脱敏，变更写审计且不记录密码、哈希或 token。
- **会话与改密**：`users` 新增 `must_change_password`、`token_version`（迁移 `s3b4c5d6e7f8`）；停用、角色调整、重置密码和自助改密会递增版本并撤销 refresh session，HTTP/WS 校验版本。既有 WS 在提交后收到 4001 关闭，其他节点通过用户级 pub/sub 同步撤销，连接循环另按 30 秒间隔复核状态/版本。临时密码用户仅可访问本人 profile、自助改密和登出，前端同步强制引导并提供改密后重登失败的恢复入口；refresh 保持仅返回 access token 的既有契约。422 校验错误所有环境仅返回 `type/loc/msg`，不反射可能包含凭据的 `input/ctx`。
- **并发保护**：账号变更在事务内锁定平台管理员集合并重读 actor/target 及请求 JWT 版本，防止锁等待期间降权或重置密码后继续操作；SQLite 使用写事务等价串行化，PostgreSQL 使用 `FOR UPDATE`。修复 ORM 新列默认值在 PostgreSQL 下生成非法 `false()` 的方言问题。
- **实测**：账号生命周期最终 27 passed，覆盖五端点×调用角色×目标角色矩阵、分页/N+1、双冲突、敏感错误脱敏、最后管理员、锁后身份重载、独立连接外部版本/降权竞态和 WS 撤销；完整 `tests/contract/` 在临时 Redis 与独立 SQLite 库下最终 **284 passed / 0 failed**，当前应用与 OpenAPI 快照 192 paths / 147 schemas 完全一致。前端最终全量 129 files / 1572 passed / 4 skipped（`--maxWorkers=2`），typecheck、生产构建和限定 ESLint 通过。Cycle 6 后端非契约全量使用独立 SQLite 测试库串行执行：**7704 passed / 21 skipped / 0 failed / 0 error**；该数字早于 Task 19/20 的账号测试增补与重构，不含 `tests/contract/`。隔离 PostgreSQL 18 双会话验证“锁等待期间降权后拒绝”和“两个合法并发更新均成功”。真实浏览器验证创建账号、临时登录、URL 守卫、改密后重登，以及重置后旧 access 401。独立 Spec Review Cycle 5、6、8 为 PASS；Cycle 7 发现的竞态测试有效性问题已由 Task 20 修复并经独立变异验证。
- **契约修复**：文本预测的 `risk_level=null` 已按 suspect/第三人称“未判定”语义校验，不再与其他模态一起要求 int/str；API 保留原始 null，持久化仍由 `persistent_text_risk_level()` 保守分级。账号服务锁后改为按 ID 重读并返回受管 actor/target，避免鉴权覆盖产生的 transient 用户触发 ORM 500；actor 消失返回 401，target 消失返回 404，不合并临时高权限对象。
- **未验证/限制**：完整 Alembic 空库链仍在既有 `5f2c9d3a1b7e` 基线（初始迁移后无 `users` 表）失败，本次未重建基线；本次增量已在 SQLite 验证升级/降级，PG 并发验证使用当前 ORM 建表。完整契约目录曾有 283 passed / 1 failed（旧预测断言）及 Redis 缺失导致的超时；这些问题已修复，并由 2026-12-09 的 **284 passed** 最终运行取代，历史日志仍保留。真实 Redis 多节点故障注入未执行，跨节点即时通知失败时由最长 30 秒 WS 状态复核兜底。

### 2026-12-03 · W2-6（第一处）：打断 core.deps ↔ core.tenant_context 运行期环

- **收敛**：新增中立模块 app/core/tenant_check.py（_check_role_and_tenant +
  get_request_tenant_id + TENANT_HEADER/TENANT_STATE_KEY 逐字下沉）；deps 两处
  函数内 lazy import 改顶层单向 import；ROLE_HIERARCHY 定义下沉 contracts.py
  （deps re-export 兼容）。环变两单向：tenant_context → tenant_check → contracts、
  deps → tenant_check。认证核心路径。
- **事故记账**：新模块误名 tenant_guard.py 覆盖 P2-31 引擎层闸门 → git checkout
  恢复 + 改名 tenant_check.py，docstring 记录职责区分。
- **实测**：受影响 15 文件 278P/2F 与基线逐条一致（2F = isolation_wiring_gate
  存量债）；gates 6F/227P 与基线一致；ruff 0；importlinter 契约通过。
  gates 行号锚 deps.py 204→200（except handler 行）。
- **未验证记账**：全量 pytest 留 push 前；剩余 7 处 lazy 循环留后续批次。
### 2026-12-03 · W2-5（第一阶段）：ESLint 8→9 flat config 迁移 + 依赖树重建

- **迁移**：.eslintrc.cjs/.eslintignore → eslint.config.js（js.recommended + vueTsConfigs
  .recommended（@vue/eslint-config-typescript 14.9，内含 tseslint 8.74）+ pluginVue
  flat/recommended）；规则集逐条等价映射，lint 脚本去 --ext。devDeps：eslint ^9.39.5、
  @vue/eslint-config-typescript ^14.9、@eslint/js + globals 新增、@typescript-eslint/*
  显式包卸载。
- **三处 v7→v8/v9 默认差异回置**：no-unused-expressions off（ts8 新增 recommended）、
  no-unused-vars caughtErrors:'none'（ts8 默认 all）、reportUnusedDisableDirectives off
  （eslint 9 默认 warn）。扫描面对齐：ignores 补 dist-http/playwright 产物/.mjs/.cjs。
- **版本钉**：vue-tsc/@vue/language-core 精确钉 3.3.12（lock 重生成推 3.3.14 致
  NotificationTab v-model 假阳性，检查器行为变化非代码 bug）。BaseChart.vue
  validExportTypes 改纯类型（v8 类型位置检测，运行时零变化）。
- **实测**：eslint 0E/144W 与旧基线逐条同型（棘轮 exit 0）；vitest 全量 1546P/4S 与基线
  一致；typecheck 棘轮 0/0；build 17.27s exit 0。
- **未验证记账**：Lighthouse 复测（第二阶段）待 dev server 环境；CI lint job 以 push 后为准。
### 2026-12-03 · W2-2：拆分 TextAssessTab.vue（938 行 → 编排层 + text-assess/ 三子组件）

- **拆分**（按既有 structured-steps/ 模式）：TextAssessForm.vue（351 行，表单卡 + 提交/
  模型概览/草稿 + 分析卡，历史写入改 emit 上抛）、TextAnalyzeResultCard.vue（43 行）、
  TextAssessResultPanel.vue（543 行，ML 结果区 12 个只读 computed 随展示迁入）；
  父组件收敛为编排层 94 行（历史 composable + 事件桥接 + 历史卡）。DOM 结构与行为零变化。
- **样式 scoped 归属**：子组件专属类随迁，card-title 因 scoped 不穿透在子组件内各自复制，
  card-gap 留父（作用于子组件根节点）。
- **实测**：目标 4 测试文件 32 用例全绿（含 UserRiskPage.text.test.ts 行为安全网）；
  前端全量 vitest 123 文件 / 1546 passed / 4 skipped 与基线完全一致；lint 0 errors /
  144 warnings 零新增；typecheck 棘轮 0/0。行数 938 → 94 + 351 + 543 + 43。
- **未验证记账**：CI 前端覆盖率 T2 门禁与 Lighthouse 以 push 后为准；三子组件无独立
  单测（行为由父组件级用例覆盖），独立单测留待覆盖率升档批次。
### 2026-12-02 · W2-1c（后半）：拆分 predict.py PredictMixin（1382 行 → 5 域 Mixin + 门面组合）

- **拆分**：PredictMixin 16 方法按预测域拆 5 个 Mixin 基类（structured 535 / text 339 /
  lite 208 / physiological 248 / explain 90 行）+ 门面多继承组合还原同名类（81 行）；
  _CONFIDENCE_* 常量组与 NonFiniteLiteProbabilityError 跟随主消费者并 re-export 兼容；
  方法体零内容修改。
- **import-linter 同步**：3 条 predict -> app.ml.* 豁免精确改指 predict_physiological
  （唯一 app.ml 延迟导入处），契约测试期望元组同步。
- **锚点同步 18 处**：gates 13（文件对 x8 + ast.parse 路径 + PT_REL + read_text x4，
  按锚点字符串域内唯一命中自动映射）+ 测试 patch 5（test_p4 settings 整对象替换 x4 ->
  predict_text、asyncio.gather -> predict_structured）。
- **生成器踩坑**：import 裁剪漏 isfrom 标志（纯 import 误生成 from-import）→ ImportError，
  补标志归零；另有 docstring 三引号、类名双重拼接两处小 bug。
- **实测**：受影响全集 410P/9F 与基线逐条一致（6 gates 债 + 3 expected_risk 本地环境债）；
  MRO 冒烟通过；收集 7963 不变；棘轮 464 零变化；predict*.py ruff 全绿。
- W2-1c 全部完成（前半 scheduler.py 1fb032e + 后半本提交）。
### 2026-12-02 · W2-1c（前半）：拆分 scheduler.py（1211 行 → 门面 + 6 域模块）

- **拆分**：facade（309 行，12 个 @celery_app.task 包装器逐字保留 + 兼容 re-export + `__all__`）
  + scheduler_{support,risk,warning,intervention,archive,observability,cleanup}.py 七域
  （45–294 行）。任务名保持 `app.tasks.scheduler.<task>` 自动命名，路由表/beat/worker 注册不受影响。
- **生成器**：模块级作用域 AST 收集 + 名字粒度 import 裁剪 + logger 自动注入；v1 整句携带
  引发 F401 冗余 ×21 与 logger F821 ×32，v2 归零；8 文件 ast.parse + ruff 0.16.1 严格版全绿。
- **测试锚点同步 56 处**：test_scheduler.py 42 处 patch 目标随 impl 迁移改指域模块 + 5 处
  caplog logger 名归域（INFO/DEBUG 两处真红、ERROR/WARNING 两处碰巧过、反向断言一处）；
  test_resource_cleanup 6 + test_iss02 4 处；gates 10 处 AST 锚按函数归域（_read ×3、
  DECLINED 元组 ×4、迁移清单、文件对、_OWNER_MODULES）+ 历史注释 1 处。
- **实测**：受影响全集 438 passed / 6 failed 与基线逐条一致（Batch34/35/36 既有债）；
  收集 7963 不变；棘轮 464 零变化；stability 10 passed；ruff app/tasks 全绿；
  tests/gates 8 errors 同源。本地 ruff 0.16.1 对全 app/ 的 19 errors 均在非本次改动文件
  （与 CI 钉版 0.6.9 的规则差异噪音），不在管辖区。
- **未验证记账**：CI ruff 0.6.9/mypy 以 push 后 Lint job 为准；celery worker 实际注册
  12 任务无本地实跑；predict.py（1252 行）为 W2-1c 后半，独立提交。
### 2026-12-02 · W2-1b：拆分 test_p2_11_round11.py（9298 行 → tests/gates/ 7 文件）

- **拆分**：git rm 全仓最大测试文件（9298 行 / 43 类 / 237 用例），AST 精确切分按主题落地
  tests/gates/ 7 文件：core（9 类，收编全部共享符号，原文件头部反假闸门设计说明保留进 docstring）
  + 批次 01_11 / 12_19 / 20_25 / 26_29 / 32_34 / 35_37（最大 1842 行，负载均衡）。
- **两处拆分深度修正**：REPO parents[2]→parents[3]（tests/gates/ 深度 +1）；
  TestP233AuditHelperRatchet 的 tools 路径 parent→parents[1]（定点+注释）。
- **生成器判定语义**（踩坑记录）：import/常量是否携带按「模块/类级作用域 AST 收集」判定——
  函数体内被局部 re-import 遮蔽的引用不计入（与 ruff 作用域语义对齐）；常量连带
  （AUDIT/REGISTRY 依赖 DOCS）显式处理。中间两次矫枉（全树 walk 误报字符串字面量、
  过度剔除方法体引用致 173 failed）后按「函数体内有同名局部绑定才剔除」收敛。
- **实测**：gates 全跑 6 failed / 227 passed，失败清单与拆分前基线逐条一致（Batch34/35/36
  既有债，用例名相同仅路径前缀变化）；用例数 237 前后一致；收集总数 7963 不变；
  stability baseline 10 passed；gate convention 2 passed（read_text 棘轮 464 零变化）；
  ruff tests/gates = 8 errors 与原文件 HEAD 版逐一同源零新增（CI ruff 只扫 app/）。
- **未验证记账**：CI xdist 下 7 文件负载更均衡，以实跑为准；6 个既有失败与 ruff 8 errors
  为原文件存量债，按「触碰即改」留待后续批次（本次刻意零内容修改保可回滚）。
### 2026-12-02 · W2-1a：闸门 AST 化约定 + read_text 棘轮（Wave 2 开工）

- **普查修正**（backend.md §6 O3 两处过时说法）：p2_11 的 189 处 read_text 中**行号索引为 0**，
  全仓 40 处 split(...)[N] 形态逐条复核全为运行期数据解析（CSV/CSP/pytest 输出/AST 导入名）——
  对被测源码的行号锚点 = 0，历史锚点已在历轮 ROUND 符号化（待证 2 关闭）；AST 化存量
  ast.parse( 178 处（笔记只列 2 处先例）；read_text 实测 464 处 / 68 文件（笔记 473/73 为迁移前口径）。
- **约定落地**（c7f6301）：docs/GATES_CONVENTION.md（新闸门一律 AST/语义级、存量子串锚「触碰即改」、
  行号锚禁增）+ backend/tests/test_gate_convention.py 双守门：read_text 总数 ≤ 464（棘轮只许降）+
  行号锚点 = 0（AST 解析测试文件自身追踪 read_text 变量，检测器双向自检：合成行号锚可抓、
  运行期解析不误报）。
- **实测**：守门 2 passed（3.13s）；pytest 收集 7961 → 7963；docs 链接 0 断。
- **意义**：W2-1b（拆 p2_11 9298 行）/ W2-1c（拆 scheduler.py / predict.py）的形态锁定枷锁解除——
  拆分期间棘轮强制无新增 read_text，「触碰即改」随拆随升级子串锚。
- **未验证记账**：子串锚逐条升级是纪律约定，机器只锁总量与行号锚两量；CI 实跑（xdist）以 push 后为准。
### 2026-12-02 · W1-5 后续：定时扫描防静默首次实战 + pip-audit 三周红根因闭环

- **notify-failure 首战验证成功**（0af276e 部署后首个 schedule 失败）：11-30 10:57Z Dependency
  Security Scan 的 pip-audit 失败 →「Open issue on scheduled scan failure」job success →
  github-actions[bot] 自动开出 #110（label ci-scan-failure），端到端闭环。
- **pip-audit 三周红根因**（72453e5）：safety 3.8.1 依赖声明钉死 filelock<4.0,>=3.16.1
  （PyPI 元数据原文），pip-audit 审计树被迫落在 filelock 3.32.7 → 13 个 CVE
  （CVE-2026-112907..112940 批量披露，修复版 4.2.1 被钉死够不着）→ --strict exit 1。
  此前豁免的 nltk（PYSEC-2026-3740）是 safety 拖入的同型第一例。
- **修复**：safety 移出 requirements-dev.txt（CI safety job 自装不受影响；lock 为纯生产集不动，
  「lock 重生成后必须跑全量测试」不触发）；nltk 豁免随移除一并删除；现无任何豁免项。
- **实测**：本地复刻修复前 227 包 / filelock 3.32.7 / 13 CVE / rc=1 → 修复后 219 包 /
  filelock 4.3.2 / 0 CVE / rc=0（同一镜像同一命令，钉子拔掉 filelock 直上 4.3.2——反证此前
  3.32.7 为钉子所为而非镜像滞后）。全仓零 import safety；YAML 解析通过。
- **未验证记账**：CI 实跑待推送后验证；#110 关闭需 owner 登录；本地审计用 OSV 单源
  （PyPA 漏洞库本机连不上，11-29 尚可达），CI 用默认 PyPA 源，两源对 filelock 结论一致。
- **附带发现**：11 个 dependabot PR（#99–#109）自 10-19 起 open 无人处置；PR Quality Gates
  在其上红 = 旧分支树 × CI 现装最新 ruff（Ruff check blocking 失败），rebase 后需复核。
### 2026-11-29 · Wave 1 工程卫生批次：xdist 并行、测试树纯化、扫描防静默、生产代码 any 清零

> 承接同日 Wave 0（研究路线图 outputs/research-2026-11-29/00-ROADMAP.md 的第一、二批执行记录，outputs/ 不入库）。

- **pytest-xdist 并行**（ff0c1e1）：conftest 按 PYTEST_XDIST_WORKER 分库（串行 = test_app_main.db），
  两处引擎统一指向同一文件（首版漏改 conftest 第二引擎的硬编码回退，-n 4 撞出 984 个 no such table，
  已修并注释钉住耦合）。本地 2042 用例子集：串行 4 failed/2038 passed/218s vs 并行 4 failed/2038 passed/83s，
  **逐例一致、提速 2.6×**；4 个失败为 test_canary_manager 既有基线（HEAD 旧 conftest A/B 复现）。
  CI coverage.yml 接入 `-n auto --dist loadfile`（文件级分发保序，回滚 = 删两行）。
- **测试树纯化**（f343629）：对 134 个非测试 .py 逐个 git grep 引用审计 + 动态发现扫描，零引用的 47 个
  （round13 批次 mutate_* 为主）git mv 至 backend/tools/archive/；被引用的 84 个（含 6 个 __init__.py
  与 README 复现命令指向的活工具）留任。pytest 收集 7961 不变；stability baseline_test 10 passed。
- **仓库卫生**（01d6dc1）：新建 docs/README.md 总索引（现状层/评估安全论文/运维/过程文档清点，33 链接
  0 断）；alert_rules.py:7 漂移注释改指 infra/grafana/provisioning/alerting/rules.yaml。
- **口径收口**（c9de7d2）：README 文档索引补「生产复现入口 vs 一键脚本产物」；重算生理 README 陈旧
  sidecar（58 个 sidecar 全比对：56 一致 / 2 陈旧，另一处为目标未跟踪的既有不一致未动）。
- **定时扫描防静默**（0af276e）：container-scan / dependency-scan 加 notify-failure job（schedule 失败
  自动开 issue，label 去重，GITHUB_TOKEN+curl 实现，不引入新第三方 action）；container-scan 头注释
  「已发布镜像」改为「HEAD 现场 build」。
- **生产代码 any 清零**（69d89d4）：dedupedGet 泛型默认值 any→unknown，requestData/requestPageData
  入参放宽、内部收窄（93 个调用点由包装器吸收）；3 处 blob 调用补 <Blob>；noImplicitAny 打开（0 错，
  干净翻转）；ESLint 棘轮 145→144。vitest 123 文件 1546 passed。
- **CI 读数（push 5680703 后复核，2026-11-29）**：8 条 run —— e2e / harness / lighthouse / secret-scan /
  deployment-window / frontend-coverage **全绿**（frontend-coverage 绿 = T2 门禁 60/60/50/60 在 CI 生效，
  W0-5 升档被验证）；Coverage 仍红（既有失败基线），但 **xdist 首跑成功：测试步 20.9min → 7min（3.0×）、
  job 24.1min → 10min，coverage/Codecov 上传正常**（pytest 完整跑完、无 worker 崩溃；具体失败清单在
  run 页 step summary，需登录查看）；contract-tests 仍红（279 收集错误已修，现为 30s 运行期失败，
  artifact `contract-test-results` 107KB 需 owner 登录下载）。da5f589 批次：v1.39-alerting-e2e 由 12 秒挂
  变为 compose 插值通过、死在 Start stack（3.5min，疑似现场 build/起栈），artifact `v139-alerting-e2e-logs`
  4KB 同样需登录。
- **未验证记账**：CI 上 xdist 全量结论、lint 棘轮 144、前端 T2 覆盖率门禁均需本批 push 后复核；'
  notify-failure 需等下一次 schedule 失败验证；docs/onboarding/ 仍未跟踪；45 个过程文档归档、
  _experiments 移出、前端测试侧 410 处 any 收敛转入后续批次。
### 2026-11-29 · Wave 0 止血批次：基线同步、依赖收口、lint 进 CI、门禁对齐与 lock 清零

> 本批次不是「审计→闸门→变异」的 ROUND 条目，而是把 2026-11-29 四路研究笔记
> （outputs/research-2026-11-29/，31 条机会，outputs/ 不入库）整合成路线图后执行的
> 第一批 6 项；各提交说明内有逐项实测读数，本条只记结论与未验证项。

- **提交 11-09 遗留的 8 个文件（4 组）**：9ba159f 阈值基线同步（structured 25/45/65/85 →
  20/70/93/97，52c4616 连带）、98a44bd population_scope 披露与 is_latest 统一入口（b5a1026 连带）、
  a71cd8f conftest libmagic 替身 `__spec__` 为 None（CI contract-test 279 errors 根因）、
  32ab391 v1.39-alerting-e2e 补 compose 必需 env。6 个测试文件本机 209 passed / 8.88s。
- **删 puppeteer + chrome-launcher**（63ff818）：全仓零引用，R-N-001 两条 high 的引入链；
  `npm ls extract-zip` 为空、lock 中 0 处。lighthouse 仍传递引入 puppeteer-core 25.13.0 /
  @puppeteer/browsers 3.2.4（不依赖 extract-zip）。typecheck rc=0、vite build rc=0、
  vitest 123 文件 1546 passed / 4 skipped。台账 R-N-001 转已处置（7ef48c6）。
- **ESLint 首次纳入 CI**（26c7d67）：pr-quality-gates frontend-tests job 加 `npm run lint --
  --max-warnings 145`；修掉 2 个存量 error（request.ts 未用导入、router onError 未用参数）。
  145 warnings 中 127 条 vue/html-indent 系与 prettier 模板缩进口径冲突，棘轮不做大面积重排。
- **前端覆盖率门禁 T0 → T2**（ae461f5）：vitest thresholds 50/50/40/50 → 60/60/50/60，
  本地实测 Stmts 66.81 / Branch 60.37 / Funcs 62.73 / Lines 69.42，同步 COVERAGE_ROADMAP。
  后端 `--cov-fail-under=60` 升 T3 按路线图规则暂缓：main 最近 3 次 push 的 Coverage 为
  failure / cancelled / failure（2026-11-09），需先连续 3 次绿。
- **lock 定向升级 6 包**（7baff44）：pip-audit 62 条 / 6 包 → 0（PyPA 与 OSV 两库一致），
  125→125 包无增删；本机 venv 装 6 包后 18 个目标文件 878 passed。
  **作用范围**：backend/Dockerfile 只从 lock 取 31 个白名单 pin，这 6 个包不在其中（镜像里是
  未钉传递依赖、构建时取最新），故 container-scan 红灯不能断定由此修复。
- **仓库卫生**（8b1ccb6）：.gitignore 补 `.superpowers/` `.zwork/` `.screenshots/`。
- **未验证记账**：以上各项的 CI 结论（contract-tests 279 errors 是否清零、v1.39 是否过、lint 步骤、
  frontend-coverage 新阈值、container/dependency scan）均需 push 后复核；Trivy 真实清单需 owner 登录
  下载 run 46256550557 的 SARIF（本地复刻失败：Docker Hub 拉不动 trivy，GitHub release 经代理
  ~6KB/s）；vitest 首跑 1 例失败复跑全绿，具体用例未捕获；未跑本地全量后端（无 Redis）。

### ROUND_44 · 配置来源唯一性：两处兜底默认值归一到 `Settings` + 同名 env 直读显式登记

- **背景**：ROUND_43 之后对 `backend/app` 全量 AST 扫描
  `getattr(settings, "<field>", <literal>)`，13 处中有 2 处兜底值与
  `Settings` 声明默认值分叉：`predict_structured` 的
  `structured_default_model` 兜底 `v1.20`（声明 `v1.23`）、`_model_roots`
  的 `model_dir` 兜底 `None`（声明 `models`）。settings 属性缺失或被替换时
  会静默使用第二个默认值，与声明值分叉——同一配置出现两个来源。
- **修复**：两处改为直接读取 `settings.structured_default_model` /
  `settings.model_dir`（`if raw:` 保留，空串行为不变）。真实 `Settings` 恒有
  这两个字段，故生产行为不变；剩余 11 处 `getattr` 兜底实测全部等于声明默认值。
- **第二来源登记**：与 `Settings` 字段同名的环境变量直读全仓共 3 处
  （`core/cache.py` 与 `monitoring/dedup_lock.py` 的 `REDIS_URL`、
  `core/sentry.py` 的 `SENTRY_DSN`），均为有意兜底；闸门内
  `ALLOWLIST` 显式登记理由，并钉「settings 优先」与
  「main 始终透传 `settings.sentry_dsn`」。
- **闸门** `backend/tests/test_p2_67_round44_config_source_uniqueness.py`
  15 例：兜底默认值无分叉（扫描器自证 ≥11 处可见）、两漂移点直接读取且
  禁止回退 `getattr`、声明默认值钉（`v1.23` / `models`）、同名 env 直读集合
  恰好等于 ALLOWLIST（精确 3 项、理由非空、过期豁免报错）、扫描器三读法自证、
  已知 env 读取可见、非 Settings 名不误报、redis settings-first 顺序、
  sentry 库级兜底 + main 透传。
- **变异** `backend/tests/tools/mutate_round44_config_source_uniqueness.py`
  9/9 被杀死（两处兜底回退、新增同名直读 ×2、允许项变过期、兜底值 20→21、
  main 透传断开、settings 优先失效、声明默认值被改），每条还原 sha 一致，
  恢复后 15 passed（log 已 `git add -f`）。
- **连带**：两处均为单行替换（行数不变），p2_11 锚点无平移；无新增 `raise`
  （`other_raise=356` 不变），#35 桶计数不变。README 后端用例
  7,705→7,720（新增 15 例）。
- **CI 读数**：`77e7aa8` 7 个 push workflow / 10 个 check-run 全 success；Coverage
  `40174215047`（07:49:10Z→08:06:03Z，16m53s）：backend-coverage **7365 passed /
  77 skipped / 278 deselected**（与收集数 7,720 自洽），覆盖率 **86.46%**
  （门槛 60%，TOTAL 25236 语句 / 3416 未覆盖），测试步 799.64s / 13:19，
  job 16m42s；frontend-coverage 1m48s、coverage-summary 6s。另有**定时**任务
  `Container Image Security Scan`（schedule，非 push 闸门）在同一 SHA 失败：
  `Scan Backend Image` 的 Trivy 扫描 exit 1；该任务自 2026-10-04 起连续失败
  （2026-10-11 / 10-18 同一 job 同样失败），属既有基线镜像漏洞，与本次改动无关。

### ROUND_43 · 配置消费真实性：两处路由阈值接线 + window 项裁定为显式预留

- **背景**：ROUND_42 之后对 `Settings` 做全字段 AST 消费面实测（119 个字段），
  仍有 3 项在 `backend/app/` 零消费。其中 `route_feature_coverage_threshold`
  （0.80）与 `route_lite_min_text_length`（20）在 `app/core/config.py` 声明为
  「v1.25 路由配置」，代码却硬编码同值——路由层一处、`predict_lite` 一处，
  改环境变量无效，与 ROUND_42 同类缺陷。第三项
  `registry_auto_rollback_window_seconds` 的「窗口」语义从未实现。
- **接线**：`_route_structured` 的覆盖率分支改读
  `settings.route_feature_coverage_threshold`，lite 文本门槛改读
  `settings.route_lite_min_text_length`；`predict_lite` 的短文本早退改读同一
  配置（第二处 20 硬编码）。默认值 0.80 / 20 不变 ⇒ 生产行为不变；
  `backend/.env.example` 登记两项。
- **预留裁定**：`registry_auto_rollback_window_seconds` 不实现窗口语义（会改变
  回退判定行为），也不删除（避免破坏运维配置面），改为显式预留：`config.py`
  注释与 `shadow_comparison_service.should_auto_rollback` docstring / 健康统计
  注释均改写为「进程内累计，窗口语义未实现」，回退判定逻辑零改动。
- **闸门** `backend/tests/test_p2_66_round43_config_consumption_truthfulness.py`
  16 例：默认值钉（`model_fields`，环境无关）、目标函数内不得再出现字面量
  0.80/20、运行时两态（覆盖率阈值 0.99→lite / 0.05→structured；文本门槛
  100→anxiety_only / 5→lite）、`predict_lite` 两态（高门槛走长度不足分支，
  低门槛进入模型装配并因假 `_load_model_async` 抛错落到
  `lite_model_unavailable`）、window 预留文档 + 零消费、全仓「Settings 字段
  零消费」棘轮（实测集合恰好等于 ALLOWLIST；扫描器自证可见 `otel_enabled`
  与两项已接线字段）、`.env.example` 登记。变异脚本 9/9 RED + 恢复绿。
- **连带**：`inference.py` 新增 `from app.core.config import settings`，使
  p2_11 batch34 候选表的 handler 锚点 348/362→350/364，同步
  `test_p2_11_round11.py` 正文与 batch34 校验工具；无新增 `raise`
  （`other_raise=356` 不变），#35 桶计数不变。README 后端用例
  7,689→7,705（新增 16 例，既有测试仅平移锚点、用例数不变）。
- **CI 读数**：`4554ff3` 7 个 workflow / 10 个 check-run 全 success；Coverage
  `40159553886`（03:48:17Z→04:12:52Z，24m35s）：backend-coverage **7350 passed /
  77 skipped / 278 deselected**（与收集数 7,705 自洽），覆盖率 **86.47%**
  （门槛 60%，TOTAL 25236 语句 / 3415 未覆盖），测试步 1245.37s / 20:45，
  job 24m25s；frontend-coverage、coverage-summary 亦 success。

### ROUND_42 · OTel 配置面真实性：`otel_enabled` 由死配置接线为真开关

- **背景**：`backend/app/core/config.py` 的 STAB-P2-009 配置块中，`otel_enabled`
  与 `otel_resource_attributes` 全仓零消费（AST 实测）。运维改环境变量毫无效果，
  属于已定性的缺陷类「配置项存在 ≠ 被消费 ⇒ 误导运维」。第二十九批把它记为
  独立待办 E1，本轮关闭。
- **接线**：`app/core/otel.py:init_otel` 新增 `enabled: bool = True`（保持库级
  直调既有行为）与 `resource_attributes: str = ""`；判定顺序 `enabled` →
  已初始化幂等 → 依赖门 → endpoint 空。`enabled=False` 打印独立文案
  `OpenTelemetry disabled by configuration (otel_enabled=False)` 并返回
  `SKIPPED`；三条跳过路径均不置 `_otel_initialized=True`。`app/main.py:_init_otel`
  透传 `enabled=settings.otel_enabled` 与
  `resource_attributes=settings.otel_resource_attributes`。
- **资源属性**：`"k=v,k2=v2"` 解析后注入 `Resource.create(resource_attrs)`；
  畸形项（缺 `=`、空 key）逐项跳过并 `logger.debug`，解析问题不把装配打成 `FAILED`。
- **行为变更（显式声明）**：运维「只配 `OTLP_ENDPOINT`、不设 `OTEL_ENABLED=true`」
  的部署由「追踪开启」变为「追踪关闭」。`backend/.env.example` 已按 `SENTRY_*`
  写法登记五个有消费的 OTel 项，并注明默认关闭与「需另装 SDK/exporter」。
- **闸门** `backend/tests/test_p2_65_round42_otel_config_truthfulness.py` 16 例：
  默认值、开关关（endpoint 非空 + SDK 全装仍不装配）、开关开 + endpoint 空、
  成功 / 装配失败、`/health/startup` 三态（skipped 不进 `failed_components`）、
  资源属性正常/畸形/注入 `Resource.create`、main 透传 AST、`.env.example` 登记、
  全仓消费点恰好 `main.py` 一处。变异脚本 8/8 RED + 恢复绿。
- **连带**：`test_p2_11_round11.py` 第二十九批 E1 结构钉反转为
  「消费点集合恰好等于唯一位置」，运行时钉改为开关两态；`otel.py` 行号锚点
  150/168/183/197/220/222/245 → 193/211/226/240/263/265/288，`main.py` 396→401；
  `test_p2_64` 的 `TestBoundaryInterlock` 反转为唯一消费位置互锁；batch29
  probe/mutate 同步（M1 换臂）。无新增 `raise`（`other_raise=356` 不变），
  #35 桶计数不变。README 后端用例 7,673→7,689。
- **CI 读数**：`fbcbce9` 7 个 workflow / 10 个 check-run 全 success；Coverage
  `40155324311`（02:40:07Z→03:04:49Z，24m42s）：backend-coverage **7334 passed /
  77 skipped / 278 deselected**（与收集数 7,689 自洽），覆盖率 **86.43%**
  （门槛 60%，TOTAL 25235 语句 / 3425 未覆盖），测试步 1237.23s / 20:37，
  job 24m32s；frontend-coverage、coverage-summary 亦 success。

### ROUND_41 · 论文增补 §0 检测目的论（根因未明的前置边界）

- **改动**：`docs/thesis/LIMITATIONS.md` 顶部新增 §0「检测的目的论：先于一切数字的
  边界声明」，把四条立场固化为可引用前提：检测 ≠ 诊断 ≠ 解释（输出仅作人工复核队列
  前置过滤）；只认最保守口径（文本泛化只认 groupwise [C-22]，泄漏 [C-19] 与
  `stress_only` [C-12 等] 禁作效果主张）；漏报优先（Recall 及 CI 与 F1 同权报告，
  双阈值安全网成本见 §3ter [C-34 ~ C-38]）；阈值 0.5 是价值承诺而非调参
  （拒绝挑优，保守校准 [C-28] 公开为诊断）。
- **不引入新数字、不改任何指标**；`verify_thesis_numbers.py` rc=0（台账 55 条 +
  引用纪律），本地复跑确认。
- **CI 读数**：`28c4d0e` **7/7 workflow success**；backend-coverage **7318 passed /
  77 skipped / 278 deselected**（与 7,673 收集数自洽），覆盖率 **86.41%**
  （TOTAL 25,218 语句 / 3,428 未覆盖），测试步 986.00s（16:25），job 20m16s，
  Coverage workflow 20m25s；frontend-coverage、coverage-summary 亦 success。

### ROUND_40 · OTel 启动自检真实性：三态可比，失败不再伪装成 ok/未启用

- **背景**：ROUND_39 收口时如实记账的同型缺陷——`main.py` 的 `_init_otel` 丢弃
  `init_otel` 返回值，而 `init_otel` 的 bool 同时表示「未启用」与「初始化失败」。
  后果是 `/health/startup` 无法区分「追踪已就绪」「SDK 没装 / endpoint 未配」
  「装配失败」，`/health/ready` 也不会因追踪失败降级。本轮只修这一条。
- **契约**：`app/core/otel.py` 的 `init_otel` 改为三态 `OtelInit.OK / SKIPPED / FAILED`。
  `SKIPPED` 只给两条前置未启用路径（顶层 `opentelemetry` 不可导入、`otlp_endpoint`
  未配置）；配置了 endpoint 但装配抛异常 → `FAILED`；已初始化幂等 → `OK`。
  失败 / 跳过路径均不置 `_otel_initialized=True`。
- **接线**：`main._init_otel` 提为模块级——`OK`→`None`、`SKIPPED`→`SKIPPED` 哨兵、
  `FAILED`→抛 `OTelInitError`；lifespan 仍以 `record_step_sync(..., fatal=False)`
  登记，失败被记 `failed` 但不阻断启动（R-006 同语义）。`/health/startup` 由此
  如实暴露 ok / skipped / failed；`FAILED` 使 `/health/ready` 显示 `degraded`
  （HTTP 仍 200），`SKIPPED` 不进 `failed_components`、不降级。
- **闸门** `backend/tests/test_p2_64_round40_otel_startup_truthfulness.py` 16 例：
  三态契约（空 endpoint / 依赖缺失 / 装配异常 / 成功 / 幂等）+ main AST 接线
  （模块级、SKIPPED 哨兵、FAILED 必须抛、`fatal=False`）+ 运行时驱动真实
  `main._init_otel`（failed / skipped / ok）+ `/health/startup` 序列化 +
  `/health/ready` 降级边界 + `otel_enabled` 死配置互锁。变异脚本 8/8 RED + 恢复绿。
- **连带**：`test_p2_11_round11.py` 第二十九批见证改钉三态（原 `is False` 断言）、
  E3 运行时从「记 ok」反转为「failed / skipped」；`otel.py` 行号锚点
  133/151/166/180/203/205/228 → 150/168/183/197/220/222/245，`main.py` 模块级
  OSError 379→396。`test_sec_p2_003...` 的三个旧 bool 契约用例同步更名/改断言；
  batch29/30 probe 与 mutate 脚本随契约更新。新增 raise 使 #34 `other_raise`
  355→356，已按棘轮同步 `docs/P2_11_ROUND11_AUDIT.md`。
- **边界**：`otel_enabled` 死配置（E1）保持零消费，未接线；Sentry 契约、
  `SKIPPED` 哨兵机制与 p2_63 闸门未改；instrumentation 内部 handler 裁定未动。
- **CI 读数**：`b101cd7` 的 7 个 workflow 全 `success`（Secret Scan / deployment-window-check /
  contract-tests / harness-tests / e2e-tests / Lighthouse CI / Coverage）；`backend-coverage`
  **7318 passed / 77 skipped / 278 deselected**（与 7,673 收集数自洽），覆盖率 **86.41%**
  （门槛 60%），job 24m40s（workflow 24m49s）；frontend-coverage 与 coverage-summary 亦 success。

### ROUND_39 · 启动自检真实性：Sentry 未启用不再谎报 ok

- **背景**：ROUND_13 第二十七批审计发现 `init_sentry` 的两条降级路径（未配置 DSN、
  `sentry_sdk` 不可导入）都是 warning + `return`，调用方 `record_step_sync(...,
  fatal=False)` 因此把启动状态记成 **`ok`** —— `/health/startup` 无法区分「Sentry 已就绪」
  与「Sentry 根本没启用」。该信号自第二十七批起作为独立待办挂账，本轮关闭。
- **机制**：`app/core/startup_status.py` 新增 `SKIPPED` 哨兵（`SkippedStep` 单例）；
  `record_step_sync` / `record_step_async` 见到哨兵即记 `skipped`
  （不进 `failed_components`、不触发 fatal），普通返回值仍记 `ok`。
- **契约**：`init_sentry` 返回 `bool`（True 已初始化 / False 未配置 DSN 或 SDK 不可用）；
  `app/main.py` 的 `_init_sentry` 提到模块级（可测），False 时返回 `SKIPPED`。
  `fatal=False` 与 R-006「监控降级不阻断启动」语义不变。
- **闸门** `backend/tests/test_p2_63_round39_startup_truthfulness.py` 15 例：哨兵机制
  （sync/async × skipped/ok、skipped 不进失败清单）、sentry 返回值三路径、
  main 接线（AST 返回 SKIPPED + 运行时 False→skipped / True→ok，并经
  `startup_check()` 验证 `/health/startup` 序列化结果）。变异脚本 8/8 RED + 恢复绿。
- **连带**：`test_p2_11_round11.py` 第二十七批见证改名为
  `test_runtime_init_sentry_failure_records_skipped`（原断言「记 ok」正是被修掉的缺陷），
  `sentry.py` 行号锚点 103/148/163 → 107/153/168（docstring 增 5 行）。
- **CI 修复（`2eab986` 红灯）**：`test_p2_11_round11.py` 的 batch36/37 仍用硬行号锚点，
  本轮源码改动使 `startup_status.py` 的 except handler 100→118、`main.py` 模块级
  OSError 371→379；同步候选表与 verify/probe/mutate 工具（`dff864b`）。
  本地全量 p2_11 233 例绿。
- **CI 收口**：`dff864b` **7/7 workflow success**（Coverage 24m32s；
  backend-coverage 7302 passed / 77 skipped / 278 deselected，总覆盖率 86.32%）。
- **未覆盖如实记账**：`init_otel` 有同型缺陷（`main.py` 丢弃返回值，且 False 同时表示
  「未配置」与「初始化失败」，语义需先拆分），留待后续单独立项。

### ROUND_38 · 排序确定性收口（ROUND_23b 同型风险清零）

- **背景**：ROUND_23b 修预警分页时记账「全仓另有 10+ 处单键排序同型风险」。ROUND_24/25
  已把 LIMIT/OFFSET 分页补齐唯一次级键；本轮清掉剩余**非分页但影响「选哪条 / 输出顺序」**
  的单键排序——13 个函数、16 处排序点。
- **生产修复**（统一补 `id` 次级键）：咨询师用户详情三条时间线（风险/评估/干预）、危机事件
  CSV 导出、活跃干预计划选取与任务顺序（`sort_order, id`）、风险报告近 20 条、预警判定
  「上一条评估」、内容审核历史、运维看板近期审计、异常检测「每用户最新样本」窗口、
  告警升级批处理、告警归档批处理、可观测性近期失败/flush/fired、生效静默列表、偏好品类
  top3（并列按品类升序）。
- **语义安全豁免**（不改，理由登记在测试）：`SystemConfig.config_key` /
  `WarningThreshold.level` 唯一列；`review_service` / `drift` 的存在性查询；anomaly
  扫描分组 cap。
- **闸门** `backend/tests/test_p2_62_round38_order_determinism.py` 22 例：6 个行为型
  （捕获生产方法真实下发的 SQL）+ 14 个 AST 结构见证（API 层难直接调用）+ 2 个豁免前提
  锚定（唯一约束被删即红）。变异脚本 9/9 RED + 恢复绿（含 M1–M4 行为+结构双杀）。
- 更正 ROUND_23b 测试 docstring 的「10+ 处待办」记账为「已清零」。
- **CI 修复（`3546235` 红灯）**：p2_51 分页闸门抓出两处本批自身缺陷——① 已修复的
  12 个站点仍留在 `PAGING_WHITELIST`（腐烂条目），全部移除；②
  `get_recommendations` 的 `GROUP BY category` 查询被单键判据命中，登记白名单并写明
  「分组后每组一行，`cnt DESC, category ASC` 已全序，`.limit(3)` 单页」。
  本地补跑 p2_51 + p2_50 + p2_62 共 48 例全绿。
- **CI 收口**：`2fe2249` **7/7 workflow success**（Coverage 24m17s；
  backend-coverage 7287 passed / 77 skipped / 278 deselected，总覆盖率 86.32%）。

### ROUND_35 · B1–B5：ROUND_00 审计遗留的测试/脚本缺陷收口

- **B1 跨平台写盘**：`v1_30/groupwise_ci.py` 写 json 固定 `newline="\n"`，消除
  Windows（CRLF）与已提交 LF 产物的字节差，sha256 口径恢复跨平台一致。
- **B2 恒真断言**：`test_p2_47_round19_m_batch2.py` 的「匿名化触及模型 ⊆ 导出清单」
  原实现拿全部 `ast.Name` 与对照表取交集，断言恒空（无效闸门）。改为从匿名化模块
  **AST 抽取 `app.models` 导入**做对照。新断言立即暴露未登记模型
  `RefreshTokenSession`——经查其仅含 `jti/expires_at/revoked_at`（安全凭证，无 PII），
  匿名化吊销会话是安全动作而非擦除个人数据；以显式 `security_only` 豁免登记，
  并加「豁免项必须真被导入」防陈旧豁免。
- **B3 断言生产实现**：`test_p2_50_round23b_warning_order_stability.py` 前两例不再
  自建 SQL 断言自己，改为用捕获型 DB 替身调用 `list_warnings` 生产方法，对**实际
  下发语句**断言 `ORDER BY created_at DESC, id DESC` 与 LIMIT/OFFSET 下推。
- **B4 显式降级**：`test_p2_56_round29_scaler_consistency.py` 的 artifacts 缺失 skip
  改为 `reason` 明写 data-machine-only gate（CI 跳过原因可见、不静默）；审计文档同步。
- **B5 数据不入库**：`test_p2_58_round31_eatd_scaffold.py` 新增
  `test_eatd_raw_data_not_tracked`，断言 `git ls-files data/external/eatd` 为空
  （预注册承诺：只登记形态、不分发数据）。
- README 后端测试计数校准 7,582→**7,620**（ROUND_36/37 新增 37 例 + 本轮 B5 的 1 例）。
- **CI 收口**：`2546cb2` **7/7 workflow success**（Coverage 23m08s；
  backend-coverage 7265 passed / 77 skipped / 278 deselected，总覆盖率 86.32%）。

### ROUND_37 · P1 融合消融（模态缺失下的等级翻转）

- 新增 `backend/scripts/modeling/eval/v1_37/fusion_ablation.py`：在**确定性分数网格**
  （三模态各 0/10/…/100，1331 组合，穷举）上用**真实生产 `FusionEngine`** 评估
  leave-one-modality-out 的 risk_level 翻转。产物 json + 脚本生成报告
  `docs/model-evaluation/FUSION_ABLATION_REPORT.md`。
- **数据基础诚实记账**：三模态无对齐真实数据（文本 MMPsy 8379 / 生理 depresjon 157 /
  结构化 PHQ-9 且即训练标签母体）⇒ 端到端融合消融**没有数据基础**，本轮明确不做；
  合成网格只验证融合层规则行为，禁作性能/贡献度证据。
- **三条发现**：① 三模态一致时消融稳健（翻转 ≤0.23、最大 1 级 [X-07]）；
  ② 分歧时剧烈，仅剩生理模态冲突层翻转率 0.86、最大 **4 级** [X-08]
  （redistribute_weights 把 0.15 权重的生理放大到 1.0）；③ worst case
  `(0,0,90)`：完整判 0 级（无风险）、仅生理判 4 级（危机）[X-09]。
  ⇒ 工程含义：单模态请求应降级处理，未改生产代码。
- **实测发现（死分支）**：`redistribute_weights` 的「权重全零时均分」分支不可达——
  `__init__` 先除零（ZeroDivisionError）。已写成钉死该事实的测试。
- 台账新增 X-07~X-09；闸门加独立复算（调生产引擎重算 + 分层/worst case 对拍 +
  「合成非性能」口径边界断言）。论文回填 RESULTS_CHAPTER §5bis、LIMITATIONS §3quater。
- 测试 `backend/tests/test_p2_61_round37_fusion_ablation.py` 18 例；
  变异 `backend/tests/tools/mutate_round37_ablation.py` **7/7 RED + 恢复绿**
  （含 5 个**生产代码**变异：redistribute 归一化/过滤、NaN 拦截、bool 拦截、空输入默认值）。

### ROUND_36 · P1 漏报安全网（双阈值规则评估）

- 新增 `backend/scripts/modeling/eval/v1_36/`（`safety_net_lib.py` 纯函数 +
  `safety_net_analysis.py` CLI）。规则：`p>=t_high` 直接预警、`t_low<=p<t_high`
  安全网强制复核、`p<t_low` 阴性；净 Recall 把安全网捕获的阳性计入「抓到」，
  复核负担单列，预警精确率只对直接预警负责。工作点标准**先定后扫**
  （净 Recall ≥ 0.80 且复核负担最小）。
- **三条结构性发现（本轮核心）**：① 漏报率与总负担只由 `t_low` 决定，
  `t_high` 完全不参与（恒等式 `负担 = P(p>=t_low)`、`净 Recall = 1 − FN率`，
  已数值核验）；② 因此双阈值成本与「单阈值直接下调到 t_low」**恒等**，
  唯一增益是预警精确率更高（0.6815 vs 0.2620）而非更省钱；
  ③ 安全网区间 `[0.11, 0.60)` 阳性率 0.1905 **低于**基准率 0.2163 ⇒ 无判别力。
- **诚实结论**：净 Recall 0.9845 的代价是 81.25% 样本进入人工流程，
  接近全员初筛 ⇒ **单独使用文本模态做漏报安全网在成本上不成立**；
  根因是文本概率低分区间信息量不足，可行方向是把安全网做在融合层（未做）。
- 台账新增 C-34~C-38；闸门 `verify_thesis_numbers.py` 加独立复算
  （flatnonzero 路径 + 恒等式/成本等价校验 + posix 路径断言）；
  论文回填 RESULTS_CHAPTER §4quater、LIMITATIONS §3ter、REVIEWER_QA Q11。
- 测试 `backend/tests/test_p2_60_round36_safety_net.py` 19 例；
  变异 `backend/tests/tools/mutate_round36_safety_net.py` **7/7 RED + 恢复绿**
  （含「NaN 逃逸」真缺陷：`NaN < target` 为 False 会让无阳性配置混进可行集）。


### ROUND_33 · P1 校准分析（Brier / ECE / MCE / calibration slope / DCA）

- 新增 `backend/scripts/modeling/eval/v1_33/calibration_lib.py`（纯函数库）与
  `calibration_analysis.py`（四单元 CLI）。**只读已落盘的逐样本 csv**，不跑模型、
  不读 metrics.json / registry 旧值；点估计与 bootstrap CI 共用同一套实现，避免
  「CI 一种算法、点估计另一种」的隐性不一致。
- 口径边界按 ROUND_27/30 的裁定保持：主口径 = 文本 groupwise OOF（n=8379 / 1277 组，
  唯一可引用泛化口径）；生理切分 n=157 为次级（小样本，引用处同句标注 n）；
  两个 transfer 单元（文本×OOD 2523、生理×Kaggle 10000）**仍为压力测试**，
  禁作外迁引用。
- 主要读数：文本 groupwise Brier 0.1280 [0.1184, 0.1376]、ECE 0.0855 [0.0710, 0.1069]、
  校准斜率 1.3466（>1 ⇒ 概率偏保守/欠自信，与阈值读数 Recall 0.5375 自洽）；
  DCA 显示模型净获益在阈值 [0.03, 0.99] 优于「全员干预」。
- 接入台账 C-26 ~ C-33 与论文素材包（RESULTS_CHAPTER §4ter、LIMITATIONS §3bis、
  REVIEWER_QA Q9/Q10）；`verify_thesis_numbers.py` 增加校准/DCA 的**独立复算**
  （ECE 用显式区间遍历、slope 用 Nelder-Mead 最小化 logloss，与库的 Newton 路径不同）。
- 测试 `backend/tests/test_p2_59_round33_calibration.py` 16 例；变异
  `backend/tests/tools/mutate_round33_calibration.py` **7/7 全部 RED + 恢复绿**
  （含「DCA 符号翻转在 FP=0 时测不出」这一测试覆盖缺陷的修复记录）。

### ROUND_33 修复 · 跨平台路径缺陷（CI 抓出）

- **缺陷**：首版提交（`09564c5`）的 `calibration_analysis.json` 的 4 个 `source`
  字段在 Windows 上生成（`str(Path)` ⇒ 反斜杠），Linux CI checkout 下 4 个 calib
  单元全部误报「source 不存在」⇒ `backend-coverage` **3 failed / 7224 passed**
  （该 job 首轮被并发 push 取消，重跑后才暴露；本地 Windows 全绿是假象——
  路径分隔符属于交付形态）。
- **修复**：生成端 4 处改 `.as_posix()` 并重生成 json（数值零漂移，仅 4 行路径）；
  闸门与测试的路径解析做反斜杠归一化；测试新增形态钉断
  `assert "\\" not in u["source"]`。
- **验证**：p2_59+p2_55 20 passed；`verify_thesis_numbers.py` rc=0；新闸门
  变异（生成端退回 `str()`）RED→字节还原→GREEN，日志
  `backend/tests/tools/mutate_round33_pathfix_result.log`。
- **CI 结果**（修复提交 `d93e23b`）：**10/10 success**（24m39s）——
  `backend-coverage` 由 3 failed/7224 passed 转绿，缺陷闭环。

- 待发布内容在此累积。

---

## 2026-09：工程治理与供应链收敛（2026-09-01 ~ 2026-09-30）

>补记说明：本段于 2026-10-05 补记，起点为 `986b9d1`（2026-08-24）。
> 此前 CHANGELOG 自该提交起未收口，9 月共 48 笔非 merge 提交首次入库。
> 日期取自 `git log --date=short`，非发布日历。

### 供应链与依赖治理

- 安全扫描红灯清零：定位 trivy 告警真实根因为基础镜像自带
  setuptools/msgpack 旧版元数据，升级后清零剩余 HIGH（09-15）；
  容器扫描告警按风险接受处理并记录论证（09-15）
- Dependabot 忽略 pip/npm 大版本升级，并记录 `requirements.txt` 被整段重写的
  限制；关闭 pip 版本更新（09-16）
- 修复 dependency-scan 假门禁（空扫描即通过 + 退出码不可用）（09-16）
- `requirements.in` 下限对齐至 `requirements.txt` 的 CVE 修复下限（09-16）
- 锁定 SQLAlchemy <2.1 + 建库显式 psycopg2 驱动（09-26）
- 前端依赖批量升级（Dependabot 合入，09-16 ~ 09-17）：element-plus 2.14.5、
  vite 6.4.3、vitest 4.1.11、dompurify 3.4.15、@playwright/test 1.63.0、
  @types/node 22.20.2、workbox-window 7.4.1、puppeteer 24.43.1
- 后端覆盖率门禁 40% → 60%（09-24）

### CI 门禁修复

- 修复 v1.39-alerting-e2e 端口漂移：改为从 compose 动态解析宿主端口，
  消除硬编码端口与 compose 两套事实导致的持续红灯（09-16）
- 修复 db_breaker 单例分裂及 5 项过期/环境依赖测试（09-12）
- 显式声明 starlette-testclient 依赖，修复 contract-tests / Coverage 失败（09-12）
- 修复重构后失效的源码结构断言与返回值解包（09-12）

### 审查整改

- 第三轮审查收口：GDPR 存在性误判、日志注入、**生产弱 JWT 密钥**
  （引入 `_validate_jwt_secret_strength`，生产要求 ≥32 字符且字符类别 ≥2）（09-30）
- 修复审查发现的 5 项 P0 与 3 项 P1（09-30）
- P0-P3 工程硬化（09-23）

### 模型与可观测

- 双语文本模型兄弟泄漏定量 + 组级去泄漏真口径；回退模型按组级真口径重训
  并刷新评估元数据（09-08）
- 模型评估证据与降级可观测性（09-30）

## 2026-10：安全与可观测性收口（2026-10-01 ~ 2026-10-05）

> 本段随开发滚动补记。
> 里程碑收口日定为 **2026-10-31**：CHANGELOG 自 `986b9d1`（08-24）起未收口，
> 积压 122 笔提交、6 周（节奏 2.9 提交/天）。按 4 周窗口收口，避免继续积压。
> 跨到 10-06 的进展见下节。

### 依赖漏洞清零

- 重生成 `requirements.lock` 清零 **68 条依赖漏洞**；
  补漏 `requirements-dev.lock`（20+ 条 → 1 条无修复版）；记录SEC-DEP 清零台账（10-04~ 10-05）
- `dompurify` 3.4.15 → 3.4.16修补 XSS（GHSA-p98j-92pf-mc4p）。
  按`dependency.scope` 取证确认 54 条 Dependabot 告警中 **52 条为 development
  scope（不进生产产物）**，仅 2 条 runtime需处理（10-05）
- axios 升出 GHSA 漏洞区间（09-24，见上）

### CI 门禁修复

- **v1.39-alerting-e2e 红灯闭环**（09-23 起的持续红灯，非间歇故障）：
  根因为 workflow 占位 `JWT_SECRET_KEY` 仅 26 字符，低于 09-30 新增的
  生产强度下限（32）→ `Settings()` 抛错 → `alembic_migrate` exit 1。
  修复密钥 + 补失败取证（原先只抓 backend/grafana 日志，漏掉唯一报错的
  migrate 容器，artifact 仅 254 字节）；新增 8 条闸门测试（10-05）
- 修复 Lint 与 E2E Smoke 门禁失败（10-05）

### 阻断项与严重项修复（代码审查驱动）

- **PII 盲索引迁移**引用不存在的 `app_config` 表 → 改用应用层
  `compute_blind_index`；空 email 存量不再编造 hash（10-05）
- **幂等占位值** `"1"`（合法 JSON 标量）被误当首次响应重放 → 改为非法 JSON
  占位 + dict 守卫（10-05）
- **三处跨层反向依赖**（core→services / services→api / tasks→api）→ observability
  下沉 + API 层 `__getattr__` 兼容转发（10-05）
- **告警 P1→P0 升级后 severity 不回写**导致状态机永久卡死 → `apply_escalation`
  统一兜底 + 确定性时钟消除时序 flake（10-05）
- `is_latest` 补部分唯一索引（`uq_risk_assessments_latest` /
  `uq_warning_notifications_assessment`）+ 新迁移（10-05）
- 前端可空字段 `.toFixed()` 致结果卡**白屏丢数据** + CSV 出现 `"NaN%"`
  （10-05）

### 可观测性接线（此前监控资产空转）

- **Sentry 接上业务调用点**（此前 `init_sentry` 正常但零业务调用点）：
  预警推送重试耗尽（全系统后果最重 = 漏报）/ 批量漏报汇总 /
  模型产物清理保护集解析失败（误删在用模型 → 推理 503）（10-05）
- **Celery `request_id` 传播**（合规审计缺口）：原先仅 HTTP 中间件写ContextVar，
  任务在独立 worker 进程 → 日志 `req_id`恒为 `-`，无法回答"某次风险评分由
  哪次请求产生"。经 `before_task_publish` / `task_prerun` / `task_postrun`
  三信号补齐（10-05）
- 指标递增失败日志 debug → **warning**（6 处）：原为双重静默 ——
  指标失败使 Grafana 曲线变平（看似"降级率 0%"），日志又仅 debug（10-05）
- `daily_intervention_check` **超时丢失当日全部 TaskExecution**：
  原为单事务，`soft_time_limit` 超时即全量回滚 → 改为按 plan 粒度提交
  （幂等依赖 `uq_task_execution_task_user_date`）（10-05）

### 性能

- `admin_service_stats` 12 条串行 count → 1 条 SQL（仪表盘首屏）；
  语义等价性在真实 PG 15.12 上逐项验证（12/12 一致）
- `intervention_service.get_active` 消除 N+1
- ML 缓存键加**模型指纹**（mtime+size）：修复模型热替换后最长 60s 内返回
  旧模型 `risk_score` / `risk_level`（10-05）

### 模型与评估

- P2-1 结论反转：MiniLM **不换**（10-04 误判为"换"因基线做差）；
  置信度阈值收敛到唯一事实源
- BERT 权重归档 + 禁用实验入口（指向已归档权重必然失败）；
  镜像 transformers 决策 + 修正相关事实错误（10-04）
- P2-2 DeepSeek 第二意见**不做**（消融证明无独立判别力）；
  离线评估脚本与 API key 读取已就绪备查（10-05）

### 明确未做（附理由）

- **前端 45 个 vue-tsc 存量类型错误**：实测根因在 Element Plus 库侧
  （`DefaultRow = Record<PropertyKey, any>`，且 `el-table-column` 未把泛型
  `T` 暴露给插槽），只能逐处 `as` 断言、分散 15 个文件 →
  触止损线停止，**维持现状 + 保留棘轮门禁**（`vue-tsc-baseline.mjs`
  `BASELINE=45`，实测存量未恶化）。不用 `as any` 压掉，否则门禁失去意义（10-05）
- **`tracing.inject_trace_into_headers` 出站 trace 传播**：全仓出站仅
  2 个文件且均为投递第三方 Alertmanager，W3C traceparent 无消费方，
  技术收益 ≈ 0 → 关闭，改由 payload 带 `request_id`（10-05）

---

## 2026-10 · 06：里程碑 v1.33-hardening-complete 封口

> 承接上段「明确未做」中两项已推进的条目，并完成里程碑收口。
> `RELEASE_CODENAME` 由 `v1.32-observability-complete` 递增为
> **`v1.33-hardening-complete`**（SSOT：`backend/app/core/config.py:23`；
> 递增前已验证全仓唯一声明处、无残留引用、别名 `RELEASE_VERSION` 等价）。
> CHANGELOG 补记范围 `986b9d1`（08-24）至本次封口 —— 积压 **122 笔提交 / 6 周**
> （节奏 2.9 提交/天）一次性入库，按主题聚合而非逐条罗列。

### 依赖安全

- `echarts` 5.6.0 → **6.1.0**（GHSA-fgmj-fm8m-jvvx / CVE-2026-45249, XSS）。
  跨大版本人工规划迁移（`dependabot.yml` 已全局忽略 `semver-major`，
  Dependabot 不会自动开PR）→ 逐条核对官方 v6 升级指南，**破坏面为零**：
  默认主题变更零影响（11 处 series 全部显式指定 `itemStyle.color`，
  不依赖默认色板）、未用 `outerBoundsMode` / `label.rich`、
  已是 ESM `import * as`、zrender 6 由 npm 自动带入。
  体积实测对照：628.7KB → 667.7KB（+39KB / +6.2%），tree-shaking 未退化。
  验证：typecheck 仍 45（零新增）/ build ✓ / 1165 passed（10-06）

### 可观测性

- **escalation 事务持有时长埋点就位**（为量化前置，见上段最后一条）：
  新增 `escalation_notify_duration_seconds{result}`（单次 `notifier.send()`
  耗时）与 `escalation_cycle_duration_seconds`（一次 `apply_escalation()`
  ≈ 事务持有时长）。设计要点：`result` 区分成功/失败（**慢且失败最糟**）、
  buckets 显式扩至 120s/300s（默认上限 10s 会让webhook 全落 `+Inf`）、
  失败路径在 `finally` 记录、**指标上报绝不抛异常**（P1 关键路径）。
  **判读标准与改动约束已写进代码注释**：P99 < 1s → 只加监控不改结构；
  达秒级 → 按批commit 切分；且 `alert.detail` 更新与 `alert_escalated`
  日志**必须同事务**，不可为缩短事务而拆开。
  剩余：待生产采集一个完整周期分布后决策（10-06）

---

### 相对 v1.32 的增量摘要

| 维度 | 内容 |
|---|---|
| 安全 | `requirements.lock` 漏洞清零（68 条）、`dompurify` 3.4.16、`echarts` 6.1.0 |
| 正确性 | PII 盲索引迁移、幂等占位值、告警 P1→P0 状态机卡死、scheduler 超时丢当日 TaskExecution、前端可空字段白屏 |
| 可观测 | Sentry 接业务调用点、Celery `request_id` 传播、指标失败日志提至 warning、escalation 事务持有埋点 |
| 性能 | admin 12→1 条 SQL、`get_active` 去 N+1、ML 缓存键加模型指纹 |
| 架构 | 解三处跨层反向依赖（observability 下沉 + API 层兼容转发）|
| 文档 | CHANGELOG 补记 2026-09 / 2026-10 两段 |

### 里程碑遗留（仍未关闭，均带触发条件）

- **前端 45 个 vue-tsc 存量类型错误**：根因在 Element Plus 库侧
  （`DefaultRow = Record<PropertyKey, any>`，且 `el-table-column` 未把泛型 `T`
  暴露给插槽），只能逐处 `as` 断言、分散 15 个文件 → 触止损线停止，
  维持现状 + 保留棘轮门禁（`vue-tsc-baseline.mjs` `BASELINE=45`，实测存量未恶化）。
  **禁止用 `as any` 压掉**，否则门禁失去意义。
  重启条件：下次前端迭代，或 Element Plus 升级后插槽类型有变化。
- **`tracing.inject_trace_into_headers` 出站 trace 传播**：**已判定关闭**。
  全仓出站仅 2 个文件且均为投递第三方 Alertmanager，W3C `traceparent` 无消费方，
  技术收益 ≈ 0 → 改由 webhook payload 带 `request_id`。
  重启条件：出现第一个需要跨服务追踪的**我方**服务调用时。
- **escalation 持事务结构优化**：埋点已就位
  （`escalation_notify_duration_seconds{result}` 与
  `escalation_cycle_duration_seconds`），**但生产数据尚未采集**
  （两个指标未接入任何看板/告警规则，且埋点提交 `536463b` 尚未部署）。
  判读标准已写进代码注释：P99 < 1s → 只加监控不改结构；达秒级 → 按批 commit 切分。
  无论结论如何，`alert.detail` 更新与 `alert_escalated` 日志**必须同事务**。
- **Dependabot 54 条告警**：全部来自 `frontend/package-lock.json`
  （`scope`：development 52 / runtime 2），与 Python 后端无关。
  52 条 devDeps 传递链不进生产产物，不逐条升级。

---

## 2026-08 · 下旬：安全治理、RBAC 扩展与供应链加固（2026-08-15 ~ 2026-08-17）

- 新增平台管理员 `super_admin` 独立角色：后端权限矩阵 / 租户守卫 / DB 约束，前端路由 / 菜单 / 权限 / i18n 全触点（08-15）
- P0 安全修复：Grafana 告警 webhook 密钥泄漏占位符化 + 独立卷渲染，密钥不进 git（08-15）
- 后端 / 前端全量审核 P1/P2 收口：租户越权、漂移检测、认证语义、内存防护；图表实例泄漏、PII 清理盲区、错误码匹配等（08-15）
- 供应链安全治理：gitleaks 接入 CI 与本地钩子、第三方 action 按 SHA 钉扎、workflow 权限最小化、接入 Dependabot 自动升级（08-15）
- CI 门禁治理：pr-quality-gates 移除假门禁（CI-AUDIT-04）；e2e 冒烟 wrong-credentials 场景伪造 401 补齐 CORS 头（08-16）
- BERT Hub 下载 revision 钉扎接线，消除构建期下载漂移风险（08-16）
- 前端依赖升级（Dependabot 合入）：vue 3.5.41、vue-i18n 11.4.8、@vue/language-core 3.3.9、vitest 4.1.10（08-17）

## 2026-08 · 中旬：生产加固与模型验证深化（2026-08-06 ~ 2026-08-10）

- 生产问题修复：Grafana 数据源可用性与 observability PG 时间参数类型、前端 HTTPS 白屏（CSP script-src 对齐）、注册 409 冲突的默认租户种子引导（08-06 ~ 08-07）
- v1.40 后续收口：关闭 33 项审计延期 P3/P4（权限 / 可观测 / 流式导出 / i18n / UX，含 37 项单测）+ VISUAL P3/P4 16 项 + lint/ruff 清零（08-08）
- JWT RS256 切换路径收口：生产豁免 secret 校验 + 密钥路径启动校验（08-08）
- 双语文本模型零泄漏训练 + 语言路由收口（08-09）
- 新数据域外探针验证：combined_data 42K 真实域外评估；训练产物影子对拍 + 自动回退（R1/R2）（08-09）
- CI：actions 升级至 Node 24 版本系列、Codecov 接入 CODECOV_TOKEN、sklearn 兼容性声明统一回 1.5.0、safety 扫描修复（08-10）

## 2026-08 · 上旬：告警链路修复与 E2E 稳定化（2026-08-02 ~ 2026-08-04)

- H-AUDIT-01 Grafana 告警链路修复：prometheus 服务编排 / datasource 指向 / 规则 job 名对齐，消除通知黑洞（08-02）
- 观测性与契约修复：空闲误报不发样本（NoData→OK）、PG 兼容 strftime/GROUP BY、金丝雀安全、契约测试对齐真实路由（08-02）
- 容器供应链扫描（trivy 类型化 inputs）+ CodeQL v4 权限收紧（08-02）
- e2e 大规模稳定化：禁用 Service Worker、serve 开启 SPA 回退、种子开关环境变量对齐（SEED_ENABLED→ENABLE_SEED）、401 注入补 CORS 头与 OPTIONS 预检放行（08-04）
- WebSocket 兼容修复：/ws 支持 query user_id 与尾斜杠路径；pdf/jobs 权限按 created_by 放宽为登录用户（08-04）

## 2026-07 · 下旬：模型优化核心与告警基建（2026-07-21 ~ 2026-07-30）

- 模型优化核心落地：漂移监控、影子模式、评分适配、M2-BERT 预测器 + 金丝雀运维脚本（07-29）
- 新增 ML 与金丝雀测试套件：漂移检测 / 融合优先级 / 影子模式 / 特征契约等（07-29）
- Grafana 告警规则 / 联系人 / 数据源 provisioning 配置入库（07-29）
- 引入 `requirements.lock` 全量传递依赖锁定（SEC-P2-005），收敛 Docker / CI / 本地三方版本声明（07-29）
- 仓库治理：清理冗余跟踪内容（第三方库 / 运行时状态 / 违例 outputs），README 面向 GitHub 展示精修（07-29 ~ 07-30）

## 2026-07 · 中旬：审计闭环、多租户与运营能力（2026-07-10 ~ 2026-07-16）

- Phase 1~5 能力交付：
  - 多租户基础设施（Tenant 模型 + 上下文中间件 + 查询隔离）、租户管理 API、租户级审计查询 API（07-12）
  - RBAC 租户绑定、品牌配置、数据导出与越权测试（07-12）
  - 内容治理 API（审核 / 下架 / 恢复）与运营看板 API（服务指标聚合）（07-12）
  - 模型预测暂停开关（kill switch）与模型验证基础设施（临床指标、置信区间、公平性检查）（07-11）
- UI/UX 审计收口 ISS-151~164：i18n、响应式、design tokens、a11y（WCAG AA 对比度）、移动端弹窗等（07-10）
- 前端管理端扩展：AdminReportsPage / AdminObservabilityPage / AdminMonitoringPage / AdminCanaryPage 等五大页面与路由 / 权限 / i18n 对齐（07-08 ~ 07-09）
- 测试体系强化：后端覆盖率提升至 87%，修复 10+ 个存量失败用例，契约测试（schemathesis content-type 文档化）独立工作流（07-10 ~ 07-16）
- 安全与性能 P1/P2 修复 + 服务层 / API 层大文件拆分（MAINT-P2-001/002）+ production build 循环依赖 TDZ 修复（07-15）
- CI 工作流大规模修复：coverage 门禁校准、deployment-window-check、seeded fixtures 等（07-11 ~ 07-16）

## 2026-06 · 仓库奠基（2026-06-22）

- 初始化仓库并完成代码审核修复与技术债务处理
- 完成 P2 级别代码质量改进
