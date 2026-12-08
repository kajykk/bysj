# 管理员账号生命周期闭环 · 独立 Review

- Spec: `.trae/specs/2026-12-06-account-lifecycle/spec.md`
- Tasks: `.trae/specs/2026-12-06-account-lifecycle/tasks.md`
- Review 启动: 2026-12-06
- 评审方式: 全新上下文、只读独立代码审查；实现者自测与浏览器证据不替代独立判断。

## 检查点

### 数据与会话（AC-1/2/5）

- [x] 迁移默认值、NOT NULL、SQLite/PostgreSQL 方言和最小 r2 增量升降级已验证；完整历史空库链限制已披露。
- [x] JWT `ver` 对 access/refresh/WebSocket 的强制与历史 token 兼容；锁等待期间 actor 版本变化也拒绝。
- [x] 停用、角色调整、重置、自助改密后的会话撤销完整；WS 提交后 4001 关闭并有 30s 状态复核兜底。

### 强制改密（AC-4/7）

- [x] 后端仅允许 profile、自助改密、logout；refresh 保留强制改密限制，不扩大访问面。
- [x] 前端守卫、403 处理、改密后重登、状态合并与路由跳转正确；自动重登失败和两个退出路径均可恢复。
- [x] 改密成功后立即清空表单明文，不产生重定向循环；普通资料更新不覆盖 token 中已验证角色。

### 账号权限与审计（AC-3/8）

- [x] 五端点×四调用角色×目标角色的真实 HTTP 矩阵、super_admin 保护、跨租户/伪造租户头与 deleted 隐藏均通过。
- [x] 专门测试覆盖自我停用/降权/重置；管理员集合锁与事务内 active 计数保护最后管理员，证据边界已如实说明。
- [x] 锁等待后 actor/target 重读、角色范围/JWT 版本复核，no-op 不绕过；PG 合法竞态验证通过。
- [x] 列表搜索/分页边界、邮箱盲索引/脱敏、资料批量查询无 N+1、创建资料与双冲突 409 均有断言。
- [x] 四类审计完整；账号响应不含 hash，422 仅返回 type/loc/msg，不反射任何 input/ctx 秘密。

### 前端（AC-6/7）

- [x] 创建、筛选、分页、启停、角色、重置和自我禁用与后端契约一致；AC-6 独立评分 4/5。
- [x] 403/429/409/401 等错误反馈、成功刷新、表单校验和中英文案有测试；重复提交由 loading 状态防护。
- [x] 路由/菜单/i18n 清单测试同步，typecheck/build/全量前端测试通过；面包屑原始键为既有非阻断 advisory。

### 验证与交付（AC-1–8）

- [x] OpenAPI 192 paths 与快照一致，`test_api_contract.py` 214 passed；最终复跑结果追加于 Review History。
- [x] 测试计数与命令真实；历史失败已区分运行参数、串行偶发和干净 HEAD 基线复现，未删除/放宽既有测试。
- [x] AC-6=4/5、AC-7=4/5，理由和证据见 AC 与 Cycle 5；阈值均 >=4。
- [x] 本任务 diff 无临时秘密/数据库/脚本；最终交付范围排除既有未跟踪 `docs/onboarding/` 与 `backend/test-artifacts/`，未触碰或纳入。
- [x] 仅承诺最小 r2 增量迁移验证，未冒充完整空库链通过；PG 双会话、Redis 多节点限制及预测基线失败均准确披露。

## Review History

### Cycle 1 · 2026-12-06 · FAIL

独立 reviewer（fresh context，只读）实测账号测试 13 passed、live OpenAPI 与快照一致、单一 head `s3b4c5d6e7f8`，但发现以下 actionable findings：

1. **高**：既有 WebSocket 仅握手校验版本，停用/降权/重置后不会断开，违反旧 WS 会话失效要求。
2. **中**：创建账号时用户名与邮箱分别命中不同记录，`scalar_one_or_none()` 可能抛 `MultipleResultsFound`，应返回 409。
3. **中**：422 默认异常细节在非 production 回显 `input`，管理员临时密码校验失败时可能泄露明文；所有敏感密码字段必须移除 `input`。
4. **低**：改密成功但自动重登失败后仍可重复提交旧密码，应锁定已完成状态并提供明确前往登录路径。
5. **中**：Task 5 对 403/限流错误测试覆盖、Task 4 对最后管理员并发/API 证据的描述超过实际测试；需补测试或纠正证据。

Reviewer 同时指出 PG 脚本与最小迁移输出未持久化、全量日志文件命名/计数不易核对；这些属于证据可追溯性问题，应在任务记录中补充准确命令与输出位置。完整空库链和预测基线失败限制已基本如实披露。

处理：将以上 5 项 materialize 为 Task 8–12，全部完成后启动 fresh reviewer 进行 Cycle 2。

### Cycle 1 修复摘要（供 Cycle 2 核对，不替代独立验证）

- Task 8：新增提交后 WS 关闭/跨节点控制消息与独立于消息流量的 30s 状态复核；管理员三类变更及自助/邮箱重置均接入。真实 WS 测试 3 参数通过。
- Task 9：冲突查询 `.limit(1)`；双记录冲突测试通过。
- Task 10：密码/token 定位及 `json_invalid` 的 422 始终删除 `input`/`ctx`；三类请求脱敏测试通过。
- Task 11：改密成功后锁定表单、清空密码，自动重登失败提供前往登录清理路径；组件测试通过。
- Task 12：补 403/429/409/401 前端错误测试并收窄最后管理员证据表述；另补 actor `ver` 锁后复核。
- 验证：账号文件 19 passed；账号+WS 44 passed；相关后端组合 130+ / 80 passed；前端相关 15 passed、typecheck/build 通过；异常计数 396 已同步。

### Cycle 2 · FAIL

独立 Reviewer 确认 WS、双冲突、actor 版本复核和主要改密恢复已修复，但发现：

1. **中**：422 仅按错误 loc 脱敏，缺 email/username 时 `input` 为整个请求体，仍可泄露密码、reset_token、verification_code；验证码/reset_token 字段未纳入集合。
2. **低**：强制改密页底部 logout 在请求 reject 时不跳转；主恢复按钮虽有 finally，但 rejection 仍可能成为未处理异常。
3. **低**：tasks.md 保留过时的 13/6/9 计数，TR-4.5 的“并发最后管理员”措辞超过实际证据。

### Cycle 2 修复摘要

- Task 13：所有非敏感 loc 的 input/ctx 递归脱敏；敏感键扩展到 reset_token、verification_code、secret/api_key；新增真实路由整包请求体反例。账号文件 20 passed，认证/异常/token/租户/审计组合 88 passed。
- Task 14：两个退出入口均 catch 登出请求错误并在 finally 清理和跳转；组件测试覆盖 reject。相关前端 16 passed。
- Task 15：历史计数标注时间点，最后管理员改为锁+事务内计数+可达性/私有不变量证据，WS 以实际 4001 关闭断言为准。

### Cycle 3 · FAIL

独立 Reviewer 实测账号 20 passed、异常/auth 46 passed、相关前端 154+16 passed、Ruff 通过；AC-1/2/3/4/6/7/8 均通过（AC-6/7 各 4 分），但：

1. **actionable / 中**：黑名单脱敏遗漏 `password_hash`、驼峰秘密和未知嵌套字段，整包 `input` 仍可反射，AC-5 不通过。
2. **advisory / 低**：`last_login_at` 缺少成功登录写入，账号列表最近登录可能长期为空；属于既有登录统计缺口，不阻断 AC-1 的概要字段契约。
3. **advisory / 中**：既有 GDPR 自删/管理员删除可将 active 管理员置为 deleted 而不经过本功能最后管理员锁；不属于新账号管理端点路径，未据此判 AC-3 失败，但应作为独立后续安全问题评估。

### Cycle 3 修复与范围裁定

- Task 16：不再维护敏感字段黑名单；所有环境的 422 只返回 `type/loc/msg`，从机制上消除 input/ctx 反射。新增任意额外秘密字段回归，相关组合 74 passed。
- `last_login_at` 与 GDPR 删除路径不纳入本次修复：前者是既有登录统计语义，后者是独立合规/账号删除流程；均未被本 Spec 的 FR-3/6 明确覆盖。作为交付遗留风险记录，不伪装为已解决。

### Cycle 4 · FAIL

独立 Reviewer 确认 Cycle 3 的 422 问题已彻底关闭，AC-3/4/5/6/7/8 通过，但 AC-1/2 的证据不满足已批准 Pass Condition：

1. **actionable / 中**：权限测试未做到“每个端点 × 每种角色”，普通用户/咨询师仅测列表，跨租户和 super_admin 目标覆盖不完整。
2. **actionable / 中**：AC-1 的最大页大小、空结果、deleted 排除、N+1、弱密码和新账号真实临时密码登录缺少断言；Task 3 的“均有对应断言”声明过早。
3. **advisory**：账号/认证路径外的 analytics event_type 可能进入校验 msg，维持范围外记录。

### Cycle 4 修复摘要

- Task 17：新增逐端点/逐调用角色/逐目标角色真实 HTTP 矩阵、跨租户五端点与伪造租户头断言；补齐分页边界、空结果、deleted、查询数恒定、弱密码及创建后真实登录。完整账号文件 **24 passed**，Ruff 通过。
- 未改变 AC、权限实现或既有测试断言；未通过收窄验收标准消除 finding。

### Cycle 5 · 2026-12-07 · PASS

全新上下文 reviewer 独立运行账号文件 **24 passed**、Ruff 与 `git diff --check`，逐项确认 Cycle 4 两个证据 finding 已关闭：五端点/四调用角色/目标角色矩阵真实调用路由，分页、deleted、空结果、查询数恒定、弱密码和真实登录断言有效。无新增 actionable finding。

- AC-1–8：全部 `pass`。
- AC-6：**4/5**，工作流完整、权限控件和错误反馈良好；扣分于最近登录统计既有缺口及本轮未重复独立浏览器验证。
- AC-7：**4/5**，守卫、双语、校验、成功重登和异常退出恢复完整；导航 reject 的极端路径仍可作为后续健壮性改进。
- Task 1–17 全部 `completed`，无 pending/in_progress/blocked。
- 非阻断 advisory：`last_login_at` 既有写入缺口；GDPR 删除绕过最后管理员的独立风险；账号/认证路径外的 analytics 校验 msg；既有面包屑原始 i18n 键。均未被要求在本 Spec 中扩大修复。
- 交付范围注意：`docs/onboarding/` 与 `backend/test-artifacts/` 是未跟踪既有/测试产物，不属于本任务，不得纳入提交。

**Review 结论：PASS。** 最终全量复验只用于更新交付数字和发现回归，不再改变已通过的 AC 判定；若出现本功能导致的新稳定失败，将重新打开修复队列。

### Cycle 6 · 2026-12-07 · PASS

全新上下文 reviewer 只读复核 Task 18，独立运行指定审计闸门、异常分类同步、账号/WS 测试及连接管理器幂等用例，结果通过；内存对照当前 354 条候选的新旧分类，确认只有正常 `WebSocketDisconnect`（G→C）和 `TimeoutError + continue`（G→R）两条发生移动，磁盘扫描/分类产物与实扫一致。DB 复核失败 metric 使用固定 location，不携带用户、异常文本或租户标签；重复 `disconnect` 按对象身份移除，仅首次递减指标。Reviewer 另做内存故障演练：DB 复核异常后连接保留、metric 调用一次，随后空闲关闭并只注销一次。

- AC-1–8 仍全部 `pass`；AC-6/AC-7 维持 **4/5**。
- 无 actionable finding（高/中/低），无需重开实现修复队列。
- 唯一非阻断文档 advisory：README 顶部 REST 数仍为 207，而详细说明与独立探针均为 212；已修正为 212，不改变 AC 或要求重跑前端全量。
- 分类器未来可把 `"continue" in body_src` 收紧为 AST `Continue` 节点判断；当前规则只在精确超时类型且含 continue 的候选上生效，不构成本轮阻断。
- Reviewer 未重复全量后端/前端、真实 Redis 多节点故障注入、浏览器或 PostgreSQL 并发复测；这些沿用既有证据与限制。
- 并行全量期间出现的 `operation_logs` / `alert_silences` 两个 no-such-table 问题，在 reviewer 结束、无其他 pytest 并发后串行复跑 **2 passed**。随后以独立 `test_app_cycle6_isolated.db`、无其他 pytest 进程重跑非契约全量，退出码 0：**7704 passed / 21 skipped / 0 failed / 0 error**。并行运行的 1 failed/1 error 仅作为测试库干扰证据保留，不写成产品回归；最终数字不含 `tests/contract/`。

**Cycle 6 结论：PASS。**

### Cycle 7 · 2026-12-09 · FAIL

全新上下文 reviewer 复核 Task 19 的实际代码、diff、测试和证据，实测账号 **26 passed**、预测组合 **89 passed**、账号 Schemathesis **5 passed**、Ruff 与 OpenAPI 一致性通过；独立双 Session 探针确认正常版本竞态可返回 401，未发现绕权路径。TR-19.1、TR-19.3 通过，AC-1/2/4/5 维持 pass。

**Actionable I-20-1（中）**：原 `test_lock_recheck_rejects_actor_version_changed_while_waiting` 在调用前直接修改同一 actor 并 flush，删除锁后 `populate_existing` 仍会通过；no-op 用例也在同一 Session 预写降权。因此“真实锁等待窗口的外部变更必须重读”证据不足，TR-19.2 测试有效性 fail，AC-3/8 的证据子项不通过。需用两个独立 Session/连接，在等待边界由外部提交 v1 或降权，并证明移除重读后测试失败。

Advisory：预测契约的 `third_person_only` 分支未约束 decision state/reason 组合；与当前 D4 实现一致，不阻断，后续可用真实第三人称响应参数化加强。

**Cycle 7 结论：FAIL。** 实现本身未发现可绕权路径，失败项是竞态回归的有效性与 Task 19 过强证据表述；登记 Task 20 修复后重新 Review。

### Cycle 8 · 2026-12-09 · PASS

全新上下文 reviewer 只复核 Cycle 7 唯一 actionable I-20-1 及相关安全路径。确认 Task 20 的两个场景均在初查后、锁 UPDATE 前由独立 Session/NullPool 提交：版本单独变化返回 401，角色单独降权且 ver=0 返回 404；目标原本 inactive，缺少强制重读时会因 no-op 错误成功，且测试断言目标状态与审计不变。Reviewer 独立进行进程内变异，两个节点均 `DID NOT RAISE`，恢复后通过，源码 SHA256 前后一致。

- TR-20.1、TR-20.2：`pass`；AC-3、AC-8 恢复 `pass`。
- 四个写操作均使用锁后返回的 actor/target，JWT 版本、角色范围、自我保护、最后管理员和审计路径未发现新绕权。
- 实测账号文件 **27 passed**、两竞态节点 **2 passed**、Ruff 通过；完整契约日志 **284 passed / 46.65s**、非契约日志 **7704 passed / 21 skipped** 的口径核对准确，未把后者外推为包含 Task 19/20 新节点的新全量。
- 无 actionable finding，无新增 advisory。唯一文档归属小建议已在 Task 7 澄清：transient/missing 用例属于 Task 19，Task 20 负责独立连接竞态重构。
- 未重跑完整 284、7704、前端或 PG；本测试只证明 SQLite 旧身份强制重读，不冒充 PostgreSQL 真实锁等待，PG 证据沿用此前双会话验证。

**Cycle 8 结论：PASS。** Task 1–20 均为 completed，所需检查点已勾选，无待处理修复项。

## 已知范围外风险（不阻断本 Spec）

1. `last_login_at` 目前只有读取，没有成功登录写入；账号列表“最近登录”可能长期为空。建议作为独立登录统计任务处理。
2. 既有 GDPR 自删/管理员删除流程直接将账号置为 `deleted`，不经过本账号管理服务的管理员集合锁与最后管理员计数；唯一 active 管理员理论上可通过该路径自删。建议独立评估是否复用同一不变量，不应误以为本 Spec 已封堵所有删除入口。
3. 账号/认证路径外的 `analytics_events.py` 可能把 `event_type` 拼入校验 `msg`；本次仅对请求体 `input/ctx` 停止反射，未重构该既有消息。
4. 多节点 WS 控制消息依赖 Redis；Redis 故障时其他节点最迟由 30 秒账号状态复核兜底，并非跨节点即时关闭。真实 Redis 多节点故障注入未执行。
