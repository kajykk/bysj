# docs 总索引

> 2026-11-29 新建。此前 docs/ 下 600+ 个文档没有总索引，导航只能靠文件名猜。
> 分层依据 [ARCHIVE_POLICY.md](ARCHIVE_POLICY.md)：**现状层**（根保留、必须与代码一致）与**归档层**（[archive/](archive/README.md)）。
> 本索引只展开现役入口；过程文档按政策应归档，在 §4 清点后不再逐篇展开。数字类文档一律引用 SSOT，不在此重复数值。

## 1. 现状层（系统是什么、怎么跑）

| 文档 | 说明 |
|---|---|
| [architecture.md](architecture.md) | 系统架构与模块划分；专题细节见 [architecture/](architecture/) 子目录 |
| [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) · [EMERGENCY_RUNBOOK.md](EMERGENCY_RUNBOOK.md) | 部署指南 · 应急手册 |
| [COVERAGE_ROADMAP.md](COVERAGE_ROADMAP.md) | 覆盖率门禁阈值 SSOT（T0–T4，前后端） |
| [MODEL_REGISTRY.md](../backend/models/MODEL_REGISTRY.md) | 模型世系与交付口径（D5/D6）、生产复现入口、禁止引用项 |
| [CAPACITY_PLANNING.md](CAPACITY_PLANNING.md) · [RETENTION_REGISTRY.md](RETENTION_REGISTRY.md) | 容量规划 · 数据保留登记 |
| [test-overview.md](test-overview.md) · [DEMO_CHECKLIST.md](DEMO_CHECKLIST.md) | 测试总览 · 演示清单 |
| [GATES_CONVENTION.md](GATES_CONVENTION.md) | 闸门 AST 化约定：源码断言的新增/存量/行号锚三条规则与棘轮（W2-1a） |
| [ARCHIVE_POLICY.md](ARCHIVE_POLICY.md) | 本分层政策 |

## 2. 评估可信度、安全与论文（答辩 / 论文引用入口）

| 文档 | 说明 |
|---|---|
| [EVALUATION_TRUST_SUMMARY.md](EVALUATION_TRUST_SUMMARY.md) → [EVALUATION_INTEGRITY_REPORT.md](EVALUATION_INTEGRITY_REPORT.md) | 评估可信度一页摘要 → 完整报告 |
| [ML_LEAKAGE_AUDIT.md](ML_LEAKAGE_AUDIT.md) · [ML_LEAKAGE_REMEDIATION.md](ML_LEAKAGE_REMEDIATION.md) | 泄漏审计 · 补救与闸门 |
| [model-evaluation-spec.md](model-evaluation-spec.md) · [model-evaluation/](model-evaluation/README.md) | 评估口径规范 · 评估证据（校准、漏报安全网、融合消融、人群证据矩阵、真实 actigraphy 基线等） |
| [thesis/](thesis/) | 论文台账（CLAIMS_LEDGER）与章节材料 |
| [planning/](planning/) | 专项计划与结果：ROUND_45 模型整改计划、P2_R15 临床准入差距与纵向早期检测等 |
| [SECURITY_NPM_RISK_ACCEPTANCE.md](SECURITY_NPM_RISK_ACCEPTANCE.md) · [SECRET_SCAN_ALLOWLIST_2026-11-09.md](SECRET_SCAN_ALLOWLIST_2026-11-09.md) · [security/](security/) | npm 风险接受台账 · 密钥扫描豁免依据 · 安全专题 |
| [datasets/](datasets/) | 外部数据盘点（DATA_INVENTORY_2026-11） |
| [FULL_AUDIT_REPORT.md](FULL_AUDIT_REPORT.md) · [audit/](audit/) | 全量审计与历史整改 |
| [api/](api/) · [superpowers/](superpowers/) · [onboarding/](onboarding/) | API 契约说明 · 工作流方法论文档 · 从零走读手册 |

## 3. 运维

[ops/README.md](ops/README.md) 是运维 SOP 索引（发版记录、密钥轮换 `SECRET_ROTATION_2026-11` 等）。告警规则的代码化阈值在 `backend/app/core/alert_rules.py`，接入规则在 `infra/grafana/provisioning/alerting/rules.yaml`。

## 4. 过程文档清点（按 ARCHIVE_POLICY 应归档，尚未归档）

`docs/` **根目录**共 **73 个 md**（2026-12-18 在 `feat/m1-integration` `200692e` 上核实）。
复算命令：`git -c core.quotepath=false ls-tree --name-only HEAD docs/ | grep -c '\.md$'`（= 73）。
若省略 `core.quotepath=false`，8 个中文文件名会以带引号的八进制转义输出，`\.md$` 只数到 65 个。
全树用 `git -c core.quotepath=false ls-tree -r --name-only HEAD docs/ | grep -c '\.md$'` = 608
（与 `find docs -name '*.md'` 一致），其中 `docs/archive/` 占 464 个。

根目录 73 个中，**20 个**属 §1–§3 已展开的现状层入口，其余 **53 个**属过程性计划 / 审计 / 总结：

- `P2_*_ROUND*_AUDIT.md`（17 个）、`*_PROMPT.md`（10 个）、`CODE_REVIEW_2026-1*.md`（2 个）、`2026-MM-DD_*`（3 个）、`ROUND_00_ALL_ROUNDS_AUDIT.md`（1 个）= 33 个；
- 专项审计：`P2_23A_M13_AUDIT` / `P2_23B_FRONTEND_AUDIT` / `P2_31_TENANT_QUERY_AUDIT` / `P2_32_SSOT_DEDUP_AUDIT`（4 个）；
- 评估与报告：`performance-evaluation-report*`（2）、`MODEL_TEST_REPORT_v1.15` / `ROLE_TEST_REPORT_v1.15`、`physiological-test-report`、`PRODUCT_EVALUATION_REPORT`、`upgrade_baseline_202607`、`S1-S8-coverage`（8 个）；
- 清单与杂项：`整改清单_*`、`金丝雀期间其他事情`、`UI_BEAUTIFY_PLAN`、`PERSONA_DESIGN`（4 个）；
- ML 优化计划系列（4 个）：`ML优化工作流设计_v4`、`模型性能综合评估与优化计划_v4`、`系统模型性能评估与优化综合报告`、`comprehensive_model_analysis_and_optimization_plan`。是否仍是现行计划**待确认**，确认前不归档。

合计 33 + 4 + 8 + 4 + 4 = 53，与 73 − 20 对齐；`P2_*_AUDIT.md` 总数（含 4 个专项）为 21 个。
归入 §1–§3 的 20 个为：`README`、`architecture`、`ARCHIVE_POLICY`、`AUDIT_REPORT`、`CAPACITY_PLANNING`、
`COVERAGE_ROADMAP`、`DEMO_CHECKLIST`、`DEPLOYMENT_GUIDE`、`EMERGENCY_RUNBOOK`、
`EVALUATION_INTEGRITY_REPORT`、`EVALUATION_TRUST_SUMMARY`、`FULL_AUDIT_REPORT`、`GATES_CONVENTION`、
`ML_LEAKAGE_AUDIT`、`ML_LEAKAGE_REMEDIATION`、`model-evaluation-spec`、`RETENTION_REGISTRY`、
`SECRET_SCAN_ALLOWLIST_2026-11-09`、`SECURITY_NPM_RISK_ACCEPTANCE`、`test-overview`。

归档操作沿用 [archive/README.md](archive/README.md) 记录的批次流程（含相对链接修复清单）。

## 5. 仓库根入口

[README.md](../README.md) · [CHANGELOG.md](../CHANGELOG.md)（`ROUND_NN` 条目，含 CI 读数）

> `BASELINE.md`（质量基线口径）**当前树未提供**：仓库根目录与 `docs/` 下均无此文件。
> 历史基线口径见归档件 [archive/2026-09/planning/BASELINE.md](archive/2026-09/planning/BASELINE.md)（v1.6 时期，仅供追溯，不代表当前基线）。
