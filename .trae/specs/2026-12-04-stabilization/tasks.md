# DWS 质量基线与安全展示修复 - 实施计划

## Task 1: 修复 Ruff 阻断项
- **Status**: `completed`
- **Completion Evidence**:
  - `uvx ruff@0.6.9 check app/`：All checks passed，退出码 0；未新增 ignore。
  - `pytest tests/test_core_deps.py tests/test_sec_p2_007_log_sanitizer.py tests/test_p2_32_ssot.py -p no:schemathesis -o addopts=--import-mode=importlib --no-cov -q`：73 passed，退出码 0。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 修复 18 项 Ruff：未使用导入/变量、导入排序、E402；不改变业务行为。
  - 对必须保留的 E402 使用有针对性的文件级说明或现有配置，不扩大全局 ignore。
- **Acceptance Criteria Addressed**: AC-1
- **Test Requirements**:
  - `rule` TR-1.1: `uvx ruff@0.6.9 check app/` 退出码 0。
  - `rule` TR-1.2: 相关模块导入/定向测试通过，无循环导入新增。

## Task 2: 修复拆分后失效的测试守门与文档数字
- **Status**: `completed`
- **Completion Evidence**:
  - `pytest tests/test_p2_40_model_validation_round16.py tests/test_isolation_wiring_gate.py tests/gates/test_p2_11_core.py tests/test_p2_46_round22_portfolio_docs.py ...`：90 passed，0 failed。
  - 阈值守门改为扫描整个 model_engine 包；租户白名单同步 scheduler_cleanup/risk 并补充系统作用域依据。
  - `test_batch6_bucket_counts_pinned` 改用 `scan_mod.scan()` 内存结果，不再改写跟踪 JSON；README 核心模块数按实测更新为 81。
  - P2-11 行号相关测试包含在上述 90 passed 中，未发现仍需修改的行号失败。
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 更新阈值 SSOT 守门到 `predict_text.py`，并优先改为扫描 `model_engine` 包或语义 AST 引用，避免下一次移动文件再次失效。
  - 将租户查询白名单从 `tasks/scheduler.py` 同步到实际拆分模块，逐项确认系统作用域理由。
  - 修复 P2-11 行号锚点：优先使用“文件 + 函数 + except 类型/语义”定位；若必须保留行号，提供自动定位而不是手改常数。
  - 复算 README 当前核心模块、API、服务、ML、测试规模等受守门数字；不恢复历史评估结论。
- **Acceptance Criteria Addressed**: AC-2
- **Test Requirements**:
  - `rule` TR-2.1: 阈值、租户白名单、P2-11 代表批次和 README 数字守门定向测试通过。
  - `rule` TR-2.2: 不通过删除守门、跳过断言或把新文件加入无理由白名单通过。

## Task 3: 修复金丝雀测试夹具与唯一约束冲突
- **Status**: `completed`
- **Completion Evidence**:
  - `pytest tests/services/test_canary_manager.py tests/test_auto_rollback_service.py -p no:schemathesis -o addopts=--import-mode=importlib --no-cov -q`：118 passed，0 failed，0 skipped。
  - 4 个重复 RUNNING 兼容用例改为查询结果层 mock；唯一索引和生产 service 未修改，原断言保留。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 审查 `test_canary_manager.py`、`test_auto_rollback_service.py` 的 RUNNING 数据构造。
  - 普通用例使用不同 route_prefix 或在插入后续 RUNNING 前将旧记录置为终态；专门验证重复 RUNNING 兼容读取的测试需使用数据库允许的方式构造历史脏数据，或明确改为直接 mock/查询层测试。
- **Acceptance Criteria Addressed**: AC-3
- **Test Requirements**:
  - `rule` TR-3.1: 两个测试文件全部通过且无 `uq_canary_records_single_running` IntegrityError。
  - `rule` TR-3.2: 唯一索引仍在 ORM 和迁移中，未被删除或削弱。

## Task 4: 修复测试收集与 xdist/Schemathesis 兼容性
- **Status**: `completed`
- **Completion Evidence**:
  - 使用默认 importlib 模式（不覆盖 addopts）收集：7758 tests collected，退出码 0，同名 PyTorch 测试不再冲突。
  - `tests/tasks tests/services -n 2 --dist loadfile -p no:schemathesis`：正常结束，985 passed、4 failed；4 个失败随后由 Task 3 修复，修复后两文件 118 passed。
  - `.github/workflows/coverage.yml` 的非契约任务显式 `-p no:schemathesis`，并 `--ignore=tests/contract`；因为普通 TestClient 契约用例没有可被 `-m` 完整排除的标记。契约 job 不受影响。
  - `test_batch6_bucket_counts_pinned` 不再写跟踪 JSON，测试后 `scan_p2_35_batch6_result.json` 无新增 diff。
  - 全量运行另发现一次 worker node down，是否纯资源问题待 Task 5 复核；本项仅确认已定位的 Schemathesis controller 内部错误已消除。
  - 覆盖率分组复核发现 5 个历史脚本包装测试受 `scripts` 命名空间路径顺序影响；`tests/conftest.py` 显式加入仓库根与根 `scripts/` 后，单文件/分组不再意外整模块 skip。
- **Priority**: high
- **Depends On**: Task 2
- **Description**:
  - 解决 `tests/test_pytorch_mlp.py` 与 `tests/ml/test_pytorch_mlp.py` 同名模块收集冲突；优先核对是否重复文件，保留有效测试并显式区隔模块名/路径。
  - 调整非契约全量测试命令/配置，使 Schemathesis 不被无关测试加载其 xdist 钩子，或固定已验证兼容版本；不能通过禁用所有插件掩盖失败。
  - 将守门脚本输出的跟踪型结果文件改为临时输出或确保测试结束恢复，避免测试修改工作区。
- **Acceptance Criteria Addressed**: AC-4
- **Test Requirements**:
  - `rule` TR-4.1: `pytest tests/ --collect-only` 在当前 import-mode 下退出码 0，收集数明确。
  - `rule` TR-4.2: 选取曾触发问题的 tests/tasks + tests/services 代表子集，`-n 2` 正常汇总且无 INTERNALERROR。
  - `rule` TR-4.3: 测试前后 `scan_p2_35_batch6_result.json` 无额外 diff。

## Task 5: 重建一致测试环境并跑后端全量
- **Status**: `completed`
- **Completion Evidence**:
  - 已创建被 .gitignore 排除的 `backend/.venv-eval`，按 requirements.lock + requirements-dev 安装；`pip check`：No broken requirements found，退出码 0。
  - 锁定版本实测 FastAPI 0.142.2、SQLAlchemy 2.0.54、Torch 2.14.1+cpu、Transformers 5.18.0。
  - 临时 Redis 容器 `dws-eval-redis-6379` 映射 127.0.0.1:6379，仅用于测试；未改动原 dws-redis。
  - 金丝雀两文件在新环境复跑：118 passed。
  - 首次 `-n 2` 全量在约 59% 出现一次 gw0 node down，宿主机可用内存低于 1GB；停止后改为单进程串行。
  - 独立 SQLite + 无并发 pytest 的最终非契约全量（JUnit `dws-full-final2-20261205.xml`）：**7598 passed、92 skipped、1 failed、0 error**，19m31s 正常结束，无 INTERNALERROR/worker 中断。唯一失败为 HTTPException 静态计数 223 未同步；已按同一 AST 口径在 `docs/P2_11_ROUND11_AUDIT.md` 追加 223/39/382 快照，相关守门与上传/复核定向复跑 **6 passed**。
  - 前一次全量为 7593 passed、93 skipped、1 failed；失败为 20MB+1B 文件先进入 libmagic 分支。已新增 `UploadFile.size` 实际文件大小检查，真实 20MB+1B 上传与 Content-Length 前置拒绝均通过。
  - 复跑全部曾失败的守门/服务节点（独立临时库）：**479 passed**，证明并发 pytest 共用 SQLite 时的 `no such table` 与运行中旧代码不是当前业务回归。
  - 额外修复：文本统一返回 0–100 `risk_score`；旧结果落库可回退 sentiment/distress；`suspect/high_risk/crisis` 文本进入现有复核任务服务，`null` 响应等级在任务内以 1 级保守下限处理并保留原因。真实 DB 测试验证创建与 pending 幂等更新。
  - `app/` Ruff 0.6.9：All checks passed；前端 `npm run typecheck` 在新增 `risk_score` 类型后再次退出码 0。
  - 最终单次全量（R1 修复后，JUnit `reports/2026-12-05_backend_final_r3_junit.xml`）：**7609 passed、92 skipped、0 failed、0 error**，18m01s。此前一次同代码运行出现 142 failed + 1 error，全部为 `This portal is not running`，重跑未复现；异常 JUnit 另存 `reports/2026-12-05_backend_portal_abort_junit.xml`，作为偶发运行器风险保留。
  - 覆盖率复核期间另发现 5 个历史测试文件依赖其他测试先修改 `sys.path`：单独/分组运行时整模块 skip，全量运行时却执行。`tests/conftest.py` 现显式加入仓库根及根 `scripts/`，5 个文件独立复跑为 **33 passed、1 skipped**，没有删除或放宽断言。
  - 最终配置单次全量（JUnit `reports/2026-12-05_backend_final_r4_junit.xml`）再次得到 **7609 passed、92 skipped、0 failed、0 error**，7701 项，859.990s（14m20s）。分布：api 526+50 skipped、unit 593、services 851、tasks 139、ml 380、root 5120+42 skipped。
  - 最终覆盖率从 R1 后代码重新采集：api 526+50 skipped、unit 593、services 851、tasks+ml 519；根目录初次长会话在末尾 TestClient teardown 超时，改为 14 个文件组串行追加，再对路径修复涉及的 5 个文件补采。JSON `reports/2026-12-05_backend_noncontract_coverage.json` totals：**25957 statements / 22641 covered，6464 branches / 5028 covered；语句 87.2250%、分支 77.7847%、综合 85.3428%**；`coverage report --format=total` 显示整数 85，JSON 公式复算一致。该数值是分段合并覆盖率，不是单次全量覆盖率，也不包含 `tests/contract`。
- **Priority**: high
- **Depends On**: Task 3, Task 4
- **Description**:
  - 先记录当前 `pip check` 与 lock 差异；在隔离虚拟环境按 lock + dev 安装，或最小修正当前环境后明确实际口径。
  - 启动/确认仅供测试的 Redis；使用独立 SQLite 测试库，避免现有数据与容器。
  - 运行非契约全量测试；对失败按“真实回归/环境缺失/测试过期”分类并修复可在本轮处理的问题。
  - 生成 JUnit 与 coverage JSON；若因外部服务或资源阻塞，记录精确 blocked 节点，不伪造全绿。
- **Acceptance Criteria Addressed**: AC-5
- **Test Requirements**:
  - `rule` TR-5.1: `pip check` 在实际测试环境通过，或明确记录无法解决的上游冲突及影响。
  - `rule` TR-5.2: 全量会话正常退出并有总数、失败清单、覆盖率；任何剩余失败均有分类和后续 issue。
  - `rule` TR-5.3: 不触碰现有 dws 容器数据，不读取真实密钥。

## Task 6: 移除虚构医生与未经核实的热线展示
- **Status**: `completed`
- **Completion Evidence**:
  - `CrisisCard.vue` 删除虚构医生卡与电话链接，仅保留 120/110 即时危险提示及学校心理中心、可信亲友、专业机构等通用指引。
  - 中英文语言包移除 doctorName/doctorDesc/doctorPhone 和无来源热线；生产源码 grep 无目标字面量。
  - `CrisisCard.test.ts` 2 passed，覆盖禁用号码/医生字段及无 `tel:` 链接。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 删除用户设置中的虚构医生卡及中英文 `doctorName/doctorDesc/doctorPhone`。
  - 将危机资源卡改为真实、通用的即时求助提示，不再把具体热线写成已核实的全国资源；如保留 120/110，需明确仅用于即时人身危险。
  - 清理 `UserRiskPage` 与危机弹窗中无来源的具体热线号码，保留“联系当地急救/警方、学校心理中心或可信亲友”等可成立表述。
  - 增加组件测试，防止虚构号码和医生关系重新出现。
- **Acceptance Criteria Addressed**: AC-6, AC-8
- **Test Requirements**:
  - `rule` TR-6.1: 生产源码和语言包中不再存在 `138-0000-0000`、`李医生`、`Dr. Li` 及无来源热线号码字面量。
  - `rule` TR-6.2: 相关设置页/风险页测试通过，页面仍提供明确求助指引。

## Task 7: 前端通知设置呈现真实生效状态
- **Status**: `completed`
- **Completion Evidence**:
  - 类型新增可选 `effective` / `not_effective_notice`；页面显示服务端通知和三项各自生效状态。
  - `effective=false` 的免打扰/渠道控件禁用并标注“未生效·仅保存”，阈值仍可编辑；字段缺失显示“以服务端为准”。
  - `AlertSettingsCard.test.ts` 3 passed，覆盖全 true、仅 threshold true、字段缺失及保存 API。
  - 两个前端测试文件合计 5 passed；`npm run typecheck` 退出码 0。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 扩展前端 WarningSettingData 类型以接收 `effective` 和 `not_effective_notice`。
  - 在 AlertSettingsCard 中显示阈值已生效、免打扰与渠道过滤未生效；禁用未生效控件或提供明确“仅保存”标记，保存逻辑保持兼容。
  - 避免把“禁用”误解为后端拒绝保存；可保留存储能力但清楚说明不会影响实际分发。
- **Acceptance Criteria Addressed**: AC-7, AC-8
- **Test Requirements**:
  - `rule` TR-7.1: 组件测试覆盖 effective 全 true、仅 threshold true、字段缺失三种情况。
  - `rule` TR-7.2: 未生效区域有可见提示，保存阈值仍可调用原更新接口。

## Task 8: 前端回归验证与交付记录
- **Status**: `completed`
- **Completion Evidence**:
  - `npm run typecheck`：退出码 0；新增文本 `risk_score?: number | null` 后再次通过。
  - 全量 `npm test -- --maxWorkers=2`：125 files passed，1551 tests passed，4 skipped，退出码 0；新增 `UserRiskPage.crisisResources.test.ts` 随后单独运行 1 passed，最终共 126 个测试文件、1552 passed + 4 skipped。
  - `npm run build`：成功，退出码 0；仅保留 Element Plus 673.21 kB、ECharts 699.91 kB 两个既有大 chunk 警告。
  - README 已更新为 1556 个前端测试项（1552 passed + 4 skipped）。
  - 新增 `risk_score` 类型后，相关 API/危机/通知/风险页测试 **33 passed**，文本风险详情与可空渲染测试 **16 passed**。
  - 最终修复报告：`reports/2026-12-05_稳定化修复复核.md`；独立复核结论记录于 `.trae/specs/2026-12-04-stabilization/review.md`。
- **Priority**: high
- **Depends On**: Task 6, Task 7
- **Description**:
  - 运行 typecheck、相关测试、全量前端单测和生产构建。
  - 在 tasks.md 记录每个 AC 的实际命令与证据；更新独立评估报告中已解决项的状态，但不删除历史评估事实。
- **Acceptance Criteria Addressed**: AC-8
- **Test Requirements**:
  - `rule` TR-8.1: typecheck、前端全量 Vitest、build 均退出码 0。
  - `rule` TR-8.2: 报告只声明已实际验证的结果，未跑项仍明确标注。

## Issue R1-1: pending 复核任务不得被后续低风险结果降级
- **Status**: `completed`
- **Completion Evidence**:
  - `ReviewService.create_review_task` 对 pending 任务合并：等级/分数取最大值、优先级按 normal<high<crisis 取最高、crisis_override 做 OR、触发原因去重并集；历史裸字符串原因也可保留。
  - `test_pending_crisis_task_is_not_downgraded_by_lower_risk` 验证危机→疑似后仍为 4 级、95 分、crisis_review、crisis=True 且两个原因都在；相关定向测试通过。
- **Priority**: high
- **Depends On**: Task 5
- **Discovered By**: Review R1
- **Description**:
  - 同一用户已有 pending 危机任务时，后续 suspect/低风险文本会把 risk_level、priority、crisis_override 和 triggers 覆盖为较低值，抹掉危机状态。
- **Acceptance Criteria Addressed**: AC-5, NFR-3
- **Test Requirements**:
  - `rule` TR-R1-1.1: 同一 pending 任务按“等级/优先级取最高、crisis OR、原因并集”合并；危机→疑似顺序后仍保留 4 级、crisis_review 和危机原因。

## Issue R1-2: 未判定文本落库不得一律按 0 级处理
- **Status**: `completed`
- **Completion Evidence**:
  - 新增 core 纯函数 `persistent_text_risk_level`：suspect/其他复核信号至少 1，high_risk 至少 3；第三人称且无其他原因保持 0；已有整数等级不变。
  - API `_common` 与 `UserDataService.analyze_text` 均使用该函数处理持久化副本，原始响应 null 不变。
  - 纯函数参数化、API 评估对象、真实日记落库测试均通过；`test_isolation_wiring_gate.py` 通过，未引入 service→API 反向依赖。
- **Priority**: high
- **Depends On**: Task 5
- **Discovered By**: Review R1
- **Description**:
  - 响应中的 `risk_level=null` 在 `_common` 持久化时经 `or 0` 变成无风险，可能跳过预警/干预判断；需要在持久化层根据三态与复核信号给出保守整数等级，同时保持 API 的 null 契约。
- **Acceptance Criteria Addressed**: AC-5, NFR-3
- **Test Requirements**:
  - `rule` TR-R1-2.1: suspect/需复核文本持久化等级至少为 1，high_risk 至少为 3；明确第三人称且无其他复核信号时可为 0；API 响应仍为 null。

## Issue R1-3: 更正第三人称语义与测试总数表述
- **Status**: `completed`
- **Completion Evidence**:
  - `predict_text.py` 注释明确：第三人称不追加本人概率复核原因，只有融合层已有危机/高分原因时才复核。
  - 最终报告分别列出历史 JUnit 7598+92+1、六段覆盖采集 7599+92、后续新增/回归用例、R3/R4 最终单次全量与分段合并覆盖率，不混用口径。
- **Priority**: medium
- **Depends On**: Task 8
- **Discovered By**: Review R1
- **Description**:
  - 第三人称转述跳过文本概率升级原因，不能笼统称为“保留复核原因”；六段 7599 与后续新增用例不能直接合并成同一最终全量口径。
- **Acceptance Criteria Addressed**: AC-8 / TR-8.2
- **Test Requirements**:
  - `rule` TR-R1-3.1: 注释和报告准确区分 suspect 与第三人称；最终报告列出实际全量 JUnit 与后续定向/最终复跑，不混淆统计范围。
