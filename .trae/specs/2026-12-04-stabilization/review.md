# DWS 质量基线与安全展示修复 - Independent Review

- [x] CP-R1: Ruff 阻断清零且未新增全局 ignore。
  - **Type**: `rule`
  - **Covers**: AC-1 / TR-1.1, TR-1.2
  - **Evidence**: Review R2 + `uvx ruff@0.6.9 check --no-cache app/` All checks passed；未新增全局 ignore。

- [x] CP-R2: 守门跟随当前模块结构，候选数量、接线边界与反弱化意图保留，README 数字可复算。
  - **Type**: `rule`
  - **Covers**: AC-2 / TR-2.1, TR-2.2
  - **Evidence**: 第 26–37 批 111 passed、核心 27 passed、其余关键守门 83 passed；Review R2 确认未见反弱化。第 28 批旧行号残留列为 LOW advisory。

- [x] CP-R3: 金丝雀唯一索引未削弱，冲突夹具与重复 RUNNING 兼容读取均有有效测试。
  - **Type**: `rule`
  - **Covers**: AC-3 / TR-3.1, TR-3.2
  - **Evidence**: 两文件 118 passed；真实 SQLite 去重读取 6 passed；ORM/迁移唯一索引仍在，Review R2 无异议。

- [x] CP-R4: 测试收集、非契约插件隔离和扫描文件只读行为可信。
  - **Type**: `rule`
  - **Covers**: AC-4 / TR-4.1, TR-4.2, TR-4.3
  - **Evidence**: 收集 7758 项退出码 0；CI 非契约任务禁用 Schemathesis 并排除 contract 目录；batch6 扫描使用内存结果。BASELINE.md 写入改为显式环境变量，不再默认改写。portal 偶发中断列为剩余风险。

- [x] CP-R5: 依赖环境一致，非契约全量与覆盖率有明确结果；并发 SQLite 污染已解释并隔离，未把未执行项计为通过。
  - **Type**: `rule`
  - **Covers**: AC-5 / TR-5.1, TR-5.2, TR-5.3
  - **Evidence**: Review R2 独立解析机器可读证据（不复读 tasks.md）。隔离环境 `backend/.venv-eval` 实跑 `pip check` = No broken requirements found；版本 fastapi 0.142.2 / sqlalchemy 2.0.54 / torch 2.14.1+cpu / transformers 5.18.0 与记录一致。解析 `2026-12-05_backend_final_r3_junit.xml` 与 `_r4_`：均 tests=7701 / failures=0 / errors=0 / skipped=92，即 7609 passed。解析 `_backend_noncontract_coverage.json` totals：25957 statements / 22641 covered、6464 branches / 5028 covered、percent_covered=85.34283334875543；独立复算语句 87.2250%、分支 77.7847%、(22641+5028)/(25957+6464)=85.3428% 三项逐位吻合。异常 JUnit 未改写：full=7691/1 failed/92 skipped、portal_abort=7701/142 failed/1 error/92 skipped。覆盖率口径为分段合并，报告已明示非单次全量插桩且不含 tests/contract。

- [x] CP-R6: 虚构医生/电话和无来源热线已从生产源码与语言包移除，危机指引仍存在且有测试。
  - **Type**: `rule`
  - **Covers**: AC-6 / TR-6.1, TR-6.2
  - **Evidence**: Review R2 源码核查通过；CrisisCard 2 passed、风险页 1 passed；虚构医生/号码与无来源热线已移除，通用求助指引保留。

- [x] CP-R7: 通知设置消费真实 effective 状态，未生效区域有可见提示且阈值保存仍可用。
  - **Type**: `rule`
  - **Covers**: AC-7 / TR-7.1, TR-7.2
  - **Evidence**: AlertSettingsCard 3 passed，覆盖全 true、仅 threshold true、字段缺失与保存；Review R2 未发现重置覆盖禁用字段。

- [x] CP-R8: 前端 typecheck、全量测试和 build 通过，报告未夸大未验证项。
  - **Type**: `rule`
  - **Covers**: AC-8 / TR-8.1, TR-8.2
  - **Evidence**: Review R2 本轮实跑三条命令：`npm run typecheck` 退出码 0（无输出）；`npm test -- --maxWorkers=2 --reporter=dot` 退出码 0，126 files / 1552 passed + 4 skipped（1556），与报告一致；`npm run build` 退出码 0（17.30s，仅 Element Plus 673.21 kB / ECharts 699.91 kB 既有大 chunk 警告）。报告 §2 分列 R3/R4 全量、六段覆盖率、偶发 portal 中断三种口径，未把未执行项计为通过。

- [x] CP-R9: 额外文本评分/落库/复核与上传修复保持 null 语义，不将非有限分数伪装成风险分，不弱化流式大小限制；已知日记链路缺口被如实披露。
  - **Type**: `rule`
  - **Covers**: NFR-2, NFR-3, TR-5.2 及本轮新增回归
  - **Evidence**: Review R2 源码+定向测试独立复核。R1-1：`review_service.py` create_review_task pending 合并取等级/分数 max、priority_rank 取最高、crisis_override 做 OR；精确节点 `test_pending_crisis_task_is_not_downgraded_by_lower_risk` 通过。R1-2：`text_fusion.py::persistent_text_risk_level`（suspect≥1 / high_risk≥3 / 第三人称无其他原因=0），`_common.py` 接线且保留 API null；`test_predict_nonfinite_guards.py::test_non_finite_risk_score.py` + 上传安全文件定向合计 **187 passed**，精确节点 + 上传安全文件 8 passed。R1-3：`predict_text.py` 第三人称 D4 注释在位，报告 §2 用 7598/7599/7609 分口径列示不混用。上传：`user_upload.py` 保留 MAX_FILE_SIZE=20MiB 流式累计 + `UploadFile.size` 前置拒绝，20MB+1B 测试在位通过。日记主链路不创建独立 review_tasks 的缺口在复核报告 §3.2/§4.10 如实披露。

## Review History

### Review R1
- **Result**: `fail`
- **Evidence**: 独立 reviewer 确认 R1 通过、R2/R3 未见反弱化、R6/R7 与数字证据基本一致；R9 被三项 actionable finding 阻断：pending 危机任务可被低风险覆盖、null 等级落库为 0、第三人称与测试总数表述不精确。
- **Remediation**: Issue R1-1、R1-2、R1-3 已建立并完成；等待 Review R2 独立复验。
  - *（R2 已于 2026-12-05 完成并通过，见下方 Review R2 条目；本行保留 R1 当时历史状态。）*

### Review R2
- **Result**: `pass`
- **Scope**: 对 R1 的三项 remediation 与三项 pending CP（R5/R8/R9）做独立复验；证据来自原始机器可读文件与当轮实跑，不复读 tasks.md 自述。
- **Evidence**:
  - R1-1/R1-2/R1-3 源码在位并定向实测（见 CP-R9）：危机任务不降级、null 保守落库且保留 API null、第三人称 D4 与测试总数分口径表述。
  - CP-R5：JUnit R3/R4 原始 tests=7701 / 0 fail / 0 error / 92 skipped；coverage JSON totals 三项独立复算逐位吻合 87.2250/77.7847/85.3428；隔离环境 pip check 通过。
  - CP-R8：本轮 typecheck / 全量 Vitest 1552+4 / build 三命令退出码 0。
  - CP-R6/R7 抽查无漂移：虚构医生与号码字面量仅存于测试断言，生产源码干净；effective 状态消费到位。
  - Ruff 钉版 0.6.9 `check app/` All checks passed（RC=0）。
- **Remaining（不阻断 pass，属产品/部署层面）**: 复核报告 §4 的 12 项（账号生命周期、训练卷/部署一致性、Alembic 空库基线、真实 PG+Redis E2E、完整契约/Playwright、临床有效性等）；日记主链路无独立 review_tasks 的事务闭环；偶发共享 TestClient portal 退出与覆盖率分段合并口径（非单次全量插桩）。以上均已如实记账，未计为通过。
