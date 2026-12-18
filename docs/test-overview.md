# Test Overview

_基线：`feat/m1-integration` `200692e`（含 M1 的 P0 / P1 / R10）。最后核对：2026-12-18。_

> 本文件是**测试分层与证据入口**，不再保存一次性的通过数快照：用例数每次提交都在变，
> 钉死数字只会让文档失真。需要读数时按下方命令现场跑；CHANGELOG 里的数字是带日期的历史快照。
> 文件数量按 `find` / `git ls-files` 现场统计，命令附在各表下。

## 1. 后端测试分层

| 目录 | `test_*.py` 文件数 | 覆盖内容 | 运行命令（`cd backend`） |
|---|---|---|---|
| `tests/`（仅直属文件） | 255 | 跨模块回归、P2 闸门聚合、STAB/PERF 用例 | 根级文件建议逐个指定；跑全量用 `python -m pytest tests -q`（会递归子目录） |
| `tests/api/` | 65 | HTTP 路由、鉴权、权限矩阵、导出、账号生命周期 | `python -m pytest tests/api -q` |
| `tests/services/` | 27 | 业务服务层与状态机 | `python -m pytest tests/services -q` |
| `tests/unit/` | 42 | 纯单元与口径对齐 | `python -m pytest tests/unit -q` |
| `tests/ml/` | 14 | 融合、优先级规则、模型管线 | `python -m pytest tests/ml -q` |
| `tests/contract/` | 6 | OpenAPI 契约（schemathesis） | `python -m pytest tests/contract -q`（需 Redis/PostgreSQL 与 dev 依赖） |
| `tests/gates/` | 7 | P2-11 拆分后的源码闸门（AST/子串锚） | `python -m pytest tests/gates -q` |
| `tests/integration/` | 5 | 跨服务集成 | `python -m pytest tests/integration -q` |
| `tests/core/` | 5 | 核心基础设施 | `python -m pytest tests/core -q` |
| `tests/tasks/` | 4 | Celery 任务 | `python -m pytest tests/tasks -q` |
| `tests/expected_risk/` | 3 | 风险分级期望值 | `python -m pytest tests/expected_risk -q` |
| `tests/degradation/` | 2 | 降级与回退场景 | `python -m pytest tests/degradation -q` |
| `tests/performance/` | 2 | 延迟/吞吐 | `python -m pytest tests/performance -q` |
| `tests/e2e/` | 1 | 全链路预测 | `python -m pytest tests/e2e -q` |
| `tests/harness/`、`tests/scripts/`、`tests/simulations/`、`tests/stability/`、`tests/tools/` | 0 | 测试脚手架/工具，不放 `test_*.py` | — |

合计 **438** 个 `test_*.py`。复算：

```bash
find backend/tests -name 'test_*.py' | wc -l
```

标记（`backend/pytest.ini`）：`integration` / `contract` / `degradation` / `slow` / `performance` /
`requires_ml` / `requires_external` / `e2e`；`--strict-markers` 生效，未登记标记会直接报错。
`asyncio_mode = auto`，单例超时 `timeout = 120`（依赖 `pytest-timeout`，未安装时配置会被静默忽略）。

## 2. M1（R01–R10）测试对照

| 项 | 内容 | 测试入口 | 记录来源 |
|---|---|---|---|
| R01 | 文本自评接入人工复核闭环 | `tests/services/test_r01_text_review_loop.py`（7 例） | CHANGELOG 2026-12-17 M1 P0 |
| R02 | 文本端点与融合端点危机分级口径统一 | `tests/unit/test_r02_crisis_grading_alignment.py`（4 例）、`tests/ml/test_fusion_priority_engine.py` | 同上 |
| R03 | 结构化阈值单源下发（`thresholds` / `threshold_source`） | `tests/api/test_user_data.py`（`R03` 标注用例，含降级路径） | 同上 |
| R04 | `/model/experiment/*` 对普通用户/咨询师 403 | `tests/api/test_r04_experiment_forbidden.py`（4 动作 × 2 角色 = 8 组参数化） | 同上 |
| R05 | 预警设置真实性收敛（非生效字段 409） | `tests/api/test_user_warning.py`（`R05` 标注用例） | 同上 |
| R06 | 最近登录写入（`last_login_at`） | `tests/api/test_auth_last_login.py`（7 例） | CHANGELOG 2026-12-18 P1 |
| R07 | GDPR 删除纳入最后管理员保护 | `tests/api/test_gdpr_last_admin.py`（6 例，其中并发例需 `BYSJ_POSTGRES_URL`，缺省跳过） | 同上 |
| R08 | Excel 异步导出（排队/状态/下载/隔离） | `tests/api/test_reports_api_extended.py::TestExcelAsyncQueue`（10 例）、`tests/services/test_excel_export_service.py` | 同上 |
| R09 | 管理端能力核对（待审内容 `summary` 等） | `tests/api/test_content_governance_api.py`（`R09` 标注用例） | 同上 |
| R10 | Alembic 空库基线重建与回放闸门 | `tests/test_stab_p2_008_migration_compat.py`（`TestR10BaselineSelfProof` 等）、`.github/workflows/migration-tests.yml` | CHANGELOG 2026-12-18 R10 |

> 只列**入口**，不在这里写死每个文件的用例总数：R03/R05/R09 的用例嵌在既有 API 测试文件内，
> 按 `pytest --collect-only` 现场统计更可靠。R10 的 PostgreSQL 15 job 由 CI 承担，本机未实跑（见 §6）。

## 3. 前端测试

| 层 | 规模 | 命令（`cd frontend`） |
|---|---|---|
| Vitest 单元/组件 | 133 个 `*.test.ts` | `npm run test`（`vitest run`）；覆盖率 `npm run test:coverage` |
| Playwright E2E | 13 个 `*.spec.ts`（`role-user` / `role-counselor` / `role-admin`、`auth`、`assessment`、`warning`、`core-flows`、`key-flows`、`harness`、`seed`、`ui-baseline`、`user-management`、`alignment-smoke`） | `npm run test:e2e`（`playwright test`） |
| 类型/构建 | — | `npm run typecheck` / `npm run build` |

复算：

```bash
find frontend/src -name '*.test.ts' | wc -l   # 133
find frontend/e2e -name '*.spec.ts' | wc -l   # 13
```

## 4. 闸门与契约

- **源码闸门**：`tests/gates/` 是 `tests/test_p2_11_round11.py` 按主题拆分的产物
  （W2-1b），约定见 [GATES_CONVENTION.md](GATES_CONVENTION.md)。守门测试为
  `tests/test_gate_convention.py`（`read_text` 棘轮只降不升、被测源码行号锚点为 0）
  与 `tests/test_importlinter_config.py`（分层 import 契约）。
- **契约快照**：`tests/contract/openapi.json` 当前 **196 paths / 147 schemas**
  （M1 P1 新增 4 条 Excel 异步导出路径，192→196；组件无变化）。复算：

  ```bash
  cd backend && python -c "import json;d=json.load(open('tests/contract/openapi.json'));print(len(d['paths']),len(d['components']['schemas']))"
  ```

- **#34 / #35 计数棘轮（基线偏移，未放宽）**：M1 新增后台降级 handler 后，
  `#35` 的桶计数与 `#34` 的 `HTTPException` 计数发生偏移，另有 3 例因本机缺
  `torch`/`asyncpg` 失败。这些失败在基线 `def1c84` 上同样存在，按纪律
  **不放宽断言、不改历史审计数字**。2026-12-18 现场复算：
  - `#34`（`TestP234RaiseClassificationSynced._classify()` 同口径）：
    基线 `HTTPException=227 / ServiceError=40 / other_raise=403`，M1 `231 / 40 / 406`；
    `P2_11_ROUND11_AUDIT.md` 最后登记为 `225 / 40 / 396`。
  - `#35`（`scan_p2_35_batch6.py` + `classify_p2_35_batch6.py` 同口径）：
    基线 `X=125 / D=24 / V=2 / 总 358`，M1 `X=127 / D=24 / V=3 / 总 361`；
    闸门钉的是 `X=122 / V=2 / D=23 / 总 354`。
  - M1 自身增量为 `HTTPException +4 / other_raise +3`、`X +2 / V +1`，其余差额为
    基线既有漂移。需要更新数字时必须先用上述脚本复算，再同步审计文档与闸门两处。

## 5. 报告产物（运行期生成，不随仓库入库）

| 产物 | 生成方式 | 默认位置 |
|---|---|---|
| 后端 harness 报告 | `python -m pytest backend/tests/test_harness.py backend/tests/test_harness_integration.py`（或在 `backend/` 下跑 harness 用例），由 `tests/harness/reporting.py` 写出 | `backend/test-artifacts/harness-report.{md,json}` |
| Playwright HTML/JSON 报告 | `cd frontend && npm run test:e2e` | `frontend/playwright-report/` |
| 覆盖率 | `npm run test:coverage`；后端显式传 `--cov=app --cov-fail-under=60`（默认 addopts 不带覆盖率） | `frontend/coverage/`、`backend/htmlcov/`、`backend/coverage.xml` |
| CI 合并报告 | `.github/workflows/test-harness.yml` 汇总后作为 workflow artifact 发布 | GitHub Actions artifact |

> 上述目录在干净检出中**不存在**，因此本文件不再提供指向它们的相对链接：先跑测试，再生效。

## 6. 已知未验证项与限制（M1）

1. **PostgreSQL 15 未实跑**：`migration-tests.yml` 新增的 PG 15.12 job 覆盖空库
   `upgrade/current/heads/check`、结构漂移拒绝与 `stamp_baseline`，但 M1 本机无 PG15/Docker，
   仅用 PGlite（PG 19 内核）与 SQLite 验证；PG 上 `init_db.py` 全流程未跑通。
2. **torch / transformers 相关 ML 用例未执行**：本机最小依赖环境缺 `torch`/`transformers`，
   `tests/api + tests/services + tests/unit + tests/ml` 目录级运行有 6 例既有实验训练/评估用例失败；
   `tests/gates` 另有 3 例因缺 `torch`/`asyncpg` 失败。均与本轮文档/索引改动无关，未跳过或放宽。
3. **契约测试未在本机运行**：缺 `schemathesis` 与 Redis 环境，M1 只同步了
   `openapi.json` 快照（196 paths / 147 schemas），未执行 `tests/contract/`。
4. **CI 待确认**：上述 PG15 job 与 M1 全量流水线尚未在远端 CI 实跑确认；
   本机只做了受影响用例与单目录回归。
5. **前端未在 M1 上重跑全量**：最近一次全量为 2026-12-06 的 129 files / 1572 passed / 4 skipped
   （CHANGELOG 快照，早于 M1 前端改动）；M1 分支当前 133 个测试文件，需 push 后以 CI 读数为准。
6. **P2 闸门存量失败**：`tests/gates` 在 M1 P1 记录为 228 passed / 5 failed，
   在 M1 P0 记录为 229 passed / 4 failed（两次运行环境不同）；失败构成见 §4。

## 7. 场景覆盖（S1–S8）

| 场景 | 后端入口 | 前端入口 | 已知缺口 |
|---|---|---|---|
| S1 认证与登录 | `backend/tests/api/test_auth_flow.py` | `frontend/e2e/role-user.spec.ts` | token 刷新/过期的完整 UI 流程 |
| S2 路由守卫与权限 | `backend/tests/api/test_routing_and_security_p0p1.py` | `frontend/e2e/role-counselor.spec.ts` | 按钮级权限检查 |
| S3 风险报告 | `backend/tests/api/test_risk_export.py` | — | 更丰富的失败快照 |
| S4 输入与推荐链路 | `backend/tests/api/test_content_recommendation.py` | `frontend/e2e/role-user.spec.ts` | 畸形输入的 UI 校验 |
| S5 干预任务流 | `backend/tests/api/test_intervention_state_machine.py`、`backend/tests/test_harness_integration.py` | — | 更多冲突路径的 E2E |
| S6 咨询师工作台 | `backend/tests/api/test_counselor_admin.py` | `frontend/e2e/role-counselor.spec.ts` | 真实咨询表单 |
| S7 管理控制台 | `backend/tests/api/test_health_and_admin_logs.py` | `frontend/e2e/role-admin.spec.ts` | 设置/模板编辑流程 |
| S8 可观测性与审计 | `backend/tests/api/test_request_id_audit.py` | — | 统一跨链索引 |

## 8. 本地测试环境（Windows）

### Windows libmagic

`tests/api` 中与上传相关的用例（`test_upload_security.py`、`test_user_upload.py`、
`test_uploads_auth.py`）依赖 `python-magic` 做 MIME 探测。Windows 上它需要
`site-packages/magic/libmagic/` 下的 `libmagic.dll` 与 `magic.mgc` 两个文件，
宿主 PATH 里没有这个目录时 `import magic` 会失败、上传接口会 fail-closed 返回 503。

1. 安装（开发依赖，不要写进 `requirements.txt`）：

   ```powershell
   backend\.venv\Scripts\python -m pip install "python-magic==0.4.27" "python-magic-bin==0.4.14"
   ```

2. 确认文件存在：

   ```powershell
   Get-ChildItem backend\.venv\Lib\site-packages\magic\libmagic
   # 期望看到 libmagic.dll / magic.mgc
   ```

3. 无需手工配置：`backend/tests/conftest.py` 会在导入 `app` 之前自动探测上述目录，
   并注入 `PATH` 与 `MAGIC`。若需要手工排查，可等价设置：

   ```powershell
   $env:PATH  = "E:\code\bysj\backend\.venv\Lib\site-packages\magic\libmagic;" + $env:PATH
   $env:MAGIC = "E:\code\bysj\backend\.venv\Lib\site-packages\magic\libmagic\magic.mgc"
   ```

4. 找不到 libmagic 时，上传类用例会在 collection 阶段被 **SKIP** 并打印原因
   （`libmagic 不可用（未找到 magic/libmagic/magic.mgc）…`），不会以 503 误判为业务失败。
   Linux/CI 上改用系统包（Debian/Ubuntu: `apt-get install libmagic1`）。

### 测试超时熔断

`pytest.ini` 配置了 `timeout = 120` / `timeout_method = thread`，依赖
`requirements-dev.txt` 中的 `pytest-timeout`。若未安装该插件，pytest 只会告警
`Unknown config option: timeout` 并静默忽略超时配置，整套测试可能在慢网络/外部
依赖处挂起。装完可用 `python -m pytest --version` 或启动日志确认插件已加载。

## Notes

- User / counselor / admin Playwright flows 应优先走真实 UI 路由、表单字段与按钮驱动的状态迁移。
- 后端 harness 报告刻意只保留轻量上下文与步骤快照，便于排障。
- 更新本文件时优先改“入口/命令/限制”，不要回填一次性的通过数；通过数只进 CHANGELOG 快照。
- `scripts/update-test-overview.py` 是旧模板替换器，当前文件已无 `{{...}}` 占位符，运行它是安全的空操作。
