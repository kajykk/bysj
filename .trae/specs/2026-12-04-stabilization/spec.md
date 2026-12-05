# DWS 质量基线与安全展示修复 - 产品需求文档

## Overview
- **Summary**: 按《2026-12-04 独立完成度评估报告》的第一阶段建议，恢复后端测试与静态门禁的可信性，并修复危机联系人、通知偏好两处用户可见的不实表达。
- **Purpose**: 让后续功能开发和部署决策建立在可重复、可解释的测试结果上，避免危机用户被虚构联系人误导，避免用户误以为免打扰和渠道过滤已生效。
- **Target Users**: 项目开发者、测试/验收人员、普通用户与咨询师。

## Goals
- 消除当前 Ruff 阻断项和代码拆分造成的测试假红。
- 让后端测试在干净、一致的依赖环境中可收集、可串行/并行执行，并得到明确的通过/失败总数。
- 修复金丝雀测试夹具与唯一约束的语义冲突。
- 使危机帮助信息真实、克制，不展示虚构医生、电话号码或未经机构核实的资源。
- 让通知设置明确区分“已生效”和“仅保存、未接入分发”。

## Non-Goals
- 不新增管理员账号生命周期、租户管理、内容治理、模型验证或运营看板 UI。
- 不重建 Alembic 基线，不修改现有生产数据库或对现有栈执行迁移。
- 不改造训练卷，不启动在线训练，不重新评估模型指标。
- 不进行完整渗透测试、压力测试、Lighthouse 或临床有效性验证。
- 不覆盖用户已有的 3 个测试文件修改，不改动 `docs/onboarding/`，不修改历史报告与状态文档。

## Background & Context
- 当前 HEAD 为 `c1a67ba8eb16522c1a86c6c8e820b5faa6b328b5`，工作区已有 3 个测试文件的未提交修复。
- Ruff 0.6.9 检出 18 项；后端全量 pytest 出现行号/路径/白名单过期、金丝雀唯一索引冲突、xdist/Schemathesis 内部错误和超时，未取得最终覆盖率。
- 危机设置页展示“李医生 / 您的主治医师 / 138-0000-0000”；多个热线号码缺少本项目内的来源与适用说明。
- 后端 `/user/warning-settings` 已返回 `effective` 和 `not_effective_notice`，但前端未消费。

## Functional Requirements
- **FR-1**: 静态检查不得存在 Ruff 阻断错误；修复不得通过扩大忽略规则或删除有用断言实现。
- **FR-2**: 测试守门必须跟随当前模块结构；行号类守门应改为语义定位或具备明确的同步机制。
- **FR-3**: 金丝雀测试数据必须满足现行“同 route_prefix 仅一个 RUNNING”的数据库约束，同时保留对重复运行记录读取兼容性的测试意图。
- **FR-4**: 测试运行不得因同名测试模块收集冲突、插件内部不兼容或测试改写跟踪文件而产生不可解释结果。
- **FR-5**: 危机设置不得显示虚构医生或虚假联系电话；可展示经确认的通用即时求助提示，机构级联系方式应由真实配置/真实绑定数据提供。
- **FR-6**: 通知设置必须展示后端返回的生效状态；未生效控件不得让用户误以为保存后会改变实际分发。
- **FR-7**: 所有修复需补充或更新回归测试，并保留验证证据。

## Non-Functional Requirements
- **NFR-1**: 不读取、打印或修改 `E:\secrets\bysj` 中的密钥，不重建/重启现有容器。
- **NFR-2**: 不删除测试、不降低覆盖率门槛、不将失败标记为跳过或预期失败。
- **NFR-3**: 变更应最小且可回滚，避免无关格式化和大范围业务重写。
- **NFR-4**: 报告中的实测数字必须来自本轮命令，不得引用历史测试结果。

## Constraints
- **Technical**: Windows + PowerShell 5；Python 3.12；前端 Vue 3/TypeScript；后端 FastAPI/SQLAlchemy/pytest。
- **Business**: 危机文案不能虚构医疗关系或提供未经核实的号码；本项目不替代专业心理危机处置。
- **Dependencies**: 后端完整测试依赖 Redis、模型文件和可选 libmagic；外部服务不可用时必须明确标记 blocked，而不是假报通过。

## Assumptions
- 用户“按建议继续”表示同意按评估报告的优先级实施；本规格将本轮细化为第一阶段和两项 P0 展示修复。
- 通用急救/报警提示可以使用 `120/110`；具体热线和机构联系人在没有可靠来源与配置前不展示。
- 测试环境可使用当前工作区 `.venv`，但若与 lock 不一致，需要先记录并尽量使用隔离环境复核。

## Acceptance Criteria

### AC-1: Ruff 阻断清零
- **Type**: `rule`
- **Given**: 当前工作区
- **When**: 使用 CI 同版本 Ruff 0.6.9 执行 `ruff check app/`
- **Then**: 退出码为 0，且没有通过新增全局 ignore 或删除检查达成
- **Pass Condition**: `Found 0 errors` 或等价空输出，退出码 0
- **Evidence**: 命令、退出码、变更 diff

### AC-2: 测试守门与当前结构一致
- **Type**: `rule`
- **Given**: 拆分后的 `model_engine`、`tasks` 和当前 README 规模
- **When**: 定向运行阈值 SSOT、租户查询白名单、P2-11 行号守门和作品集数字测试
- **Then**: 相关测试通过；若数字需要更新，必须由实际复算产生
- **Pass Condition**: 定向测试退出码 0；无“旧路径/旧行号/陈旧白名单”失败
- **Evidence**: pytest 节点 ID、结果摘要、必要的复算输出

### AC-3: 金丝雀夹具符合唯一约束
- **Type**: `rule`
- **Given**: 同 route_prefix 最多一个 RUNNING 的部分唯一索引
- **When**: 运行 `tests/services/test_canary_manager.py` 与 `tests/test_auto_rollback_service.py`
- **Then**: 不再因测试构造多个冲突 RUNNING 行而报 IntegrityError，且重复 RUNNING 的兼容读取意图仍有独立测试
- **Pass Condition**: 两个文件全部通过，没有删除唯一索引或放宽生产约束
- **Evidence**: pytest 结果与夹具 diff

### AC-4: 测试收集与运行器稳定
- **Type**: `rule`
- **Given**: 当前测试目录和依赖
- **When**: 执行测试收集以及一个使用 xdist 的代表性子集
- **Then**: 同名模块不再发生 import mismatch，代表性 xdist 运行不出现 Schemathesis `workeroutput` 内部错误
- **Pass Condition**: 收集命令退出码 0；代表性并行子集有明确 passed/failed 汇总且无 INTERNALERROR
- **Evidence**: 命令与输出摘要

### AC-5: 后端全量结果可信
- **Type**: `rule`
- **Given**: 隔离的测试数据库、可用 Redis、明确的依赖环境
- **When**: 运行非契约后端全量测试
- **Then**: 测试正常结束并给出 passed/failed/skipped 总数和覆盖率；若仍有业务失败，逐项记录为待修复问题，而不是宣称全绿
- **Pass Condition**: 会话无 INTERNALERROR/异常 worker 中断；结果有明确退出码与 XML/JSON 证据
- **Evidence**: 完整日志、JUnit/coverage 产物、失败清单

### AC-6: 危机信息真实且不误导
- **Type**: `rule`
- **Given**: 用户设置页和危机提示组件
- **When**: 检查中英文渲染内容与源码
- **Then**: 不存在“李医生/主治医师/138-0000-0000”等虚构关系或号码；不存在未经核实的具体热线号码被当作本机构资源展示
- **Pass Condition**: 相关硬编码清除，页面测试覆盖通用即时求助与无虚构联系人；类型检查和相关组件测试通过
- **Evidence**: 源码 grep、测试结果、必要的页面构建

### AC-7: 通知设置展示真实生效状态
- **Type**: `rule`
- **Given**: 后端返回 `effective.threshold_level=true`、`effective.quiet_hours=false`、`effective.notify_channels=false`
- **When**: 用户打开预警设置
- **Then**: 页面显示阈值已生效、免打扰与渠道过滤未生效的明确提示；未生效选项被禁用或清楚标记为仅保存
- **Pass Condition**: 组件测试覆盖三种 effective 状态与提示；不再让用户误以为保存即生效
- **Evidence**: Vue/TS diff、Vitest 结果

### AC-8: 变更不破坏既有前端质量
- **Type**: `rule`
- **Given**: AC-6/AC-7 的前端修改
- **When**: 运行 `npm run typecheck`、相关 Vitest 文件和 `npm run build`
- **Then**: 全部通过；不新增显式 any 或 TS 抑制注释
- **Pass Condition**: 三条命令退出码 0
- **Evidence**: 命令与结果
