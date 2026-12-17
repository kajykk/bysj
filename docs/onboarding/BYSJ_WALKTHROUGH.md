# 心理健康风险筛查系统 · 从零走读手册

> 目标读者：会 Python / FastAPI / Vue，但没有内化本仓库的人。
> 读完之后，你应该能脱稿讲清楚：**一个用户点下“开始评估”到看到风险等级，中间到底发生了什么；哪些设计是为了防止“误报/漏报/并发写坏数据”。**

## 阅读约定

本文所有结论都来自仓库代码。为了区分证据强度，统一用三种标记：

| 标记 | 含义 |
| --- | --- |
| **【代码如此】** | 能在文中给出的文件与行号处直接读到 |
| **【推断】** | 由代码结构、注释或调用关系推出，但没有逐行验证 |
| **【未验证】** | 需要实际启动服务/跑测试才能确认的运行时行为 |

另外两条纪律：

1. 本文不按目录罗列文件，而是跟着**一次请求**走。
2. 文档里说“阈值 20/70/93/97”之类数字时，都以 [risk_thresholds.py](../../backend/app/core/risk_thresholds.py) 为准；如果你在别处看到不同的数，先怀疑那里过期了。

---

## 0. 五分钟地图

系统有两条主链路，长得像但目的不同：

```
用户填写问卷 ──► POST /api/v1/user/data/collect
                   └─► RiskService.assess_structured
                         └─► model_engine.predict_structured
                               └─► 落库 + 更新 latest + 触发预警

用户/咨询师提交文本 ──► POST /api/v1/model/predict/text
                         或 POST /api/v1/user/data/text/analyze
                           └─► model_engine.predict_text
                                 └─► 危机检测 + 三态门控 + 落库
```

第三条是“融合链路”：

```
结构化 + 文本 (+ 生理) ──► POST /api/v1/model/predict/fusion
                              └─► FusionEngine 加权 + 优先级规则
```

读完后你应该能回答三个问题：

- 分数是怎么从模型概率变成 1/2/3/4 级的？
- 为什么“最新评估”必须用数据库锁和部分唯一索引？
- 为什么文本命中“自杀”不一定直接判最高级？

---

## 1. 这个系统解决什么问题

### 1.1 输入与输出

**输入**【代码如此】：

- 结构化问卷：年龄、性别、CGPA、压力、睡眠、社会支持、经济压力、家族史、学业压力、运动频率、焦虑、惊恐发作等。字段顺序在 v1.23 实验路径里被显式写死，见 [predict.py#L495-L508](../../backend/app/core/model_engine/predict.py#L495-L508)。
- 自由文本：用户自述、咨询记录、聊天片段等。
- 可选生理信号：心率、皮电等（接口存在，模型制品是否齐备另说）。

**输出**【代码如此】：

- 一个 0–100 的 `risk_score`；
- 一个 0–4 的 `risk_level`：0 无、1 轻度、2 中度、3 高度、4 危机（[risk_thresholds.py#L46-L52](../../backend/app/core/risk_thresholds.py#L46-L52)）；
- 置信度、模型 ID/版本、缺失字段、风险因子、是否需要人工复核；
- 结构化响应还会带 `thresholds` 与 `threshold_source`，告诉前端“这次分级用的是哪套尺子”。

### 1.2 谁在用，谁能看到什么

【代码如此】角色与权限在 [deps.py#L212-L260](../../backend/app/core/deps.py#L212-L260) 与租户上下文里：

- **普通用户**：只能看自己的评估、预警、干预建议。
- **咨询师**：看被授权用户的风险与预警，可处理预警、生成干预。
- **管理员/超级管理员**：跨租户管理，可看运营与审计数据。
- **系统本身**：预警、干预、复核任务由后端在落库后异步触发。

风险等级被消费的方式不止“显示颜色”：

- `risk_level >= 3` 会触发预警通知（`WarningService`），并可能自动生成干预建议；
- 文本危机命中会写审计日志，并标记人工复核；
- 金丝雀/漂移监测会消费模型输出分布，异常时自动回滚。

> **为什么要先讲业务**：因为后面每个技术设计都在服务一个业务约束——“高风险不能漏，低风险不能被大量误报淹没，历史记录不能被并发写坏”。

### 自测问题

1. 如果 `risk_level` 的默认值改成 0（而不是空/未知），最危险的后果是什么？
2. 如果前端只拿到 `risk_score` 而拿不到 `thresholds`，会出现什么产品问题？
3. 为什么“危机”要单独占一个等级 4，而不是继续用 3 级“高度”？

### 动手验证

```powershell
cd E:\code\bysj\backend
python -c "from app.core.risk_thresholds import MODALITY_RISK_THRESHOLDS, RISK_LEVEL_LABELS; print(MODALITY_RISK_THRESHOLDS); print(RISK_LEVEL_LABELS)"
```

预期能看到四套阈值和 0–4 标签。【未验证：需已安装后端依赖】

---

## 2. 系统边界与外部依赖

### 2.1 一张边界表

| 组件 | 承担什么 | 关键证据 |
| --- | --- | --- |
| Vue 3 前端 | 表单、结果面板、预警/干预页面、路由守卫、降级提示 | [guard.ts](../../frontend/src/router/guard.ts)、[riskFormatters.ts](../../frontend/src/utils/riskFormatters.ts) |
| FastAPI 后端 | 鉴权、编排、模型推理、落库、告警、指标 | [main.py](../../backend/app/main.py)、[api/v1/__init__.py](../../backend/app/api/v1/__init__.py) |
| PostgreSQL | 业务数据、`is_latest` 部分唯一索引、advisory lock | [models/risk.py#L28-L58](../../backend/app/models/risk.py#L28-L58) |
| Redis | 缓存、限流、Celery broker、jti 黑名单、幂等键 | [deps.py#L112-L123](../../backend/app/core/deps.py#L112-L123) |
| Celery worker/beat | 异步任务、定时任务、金丝雀巡检 | docker-compose 的 `celery_worker` / `celery_beat` |
| 模型制品 | `.pkl` / `.json` + 清单 + sha256 | [model_registry.py#L69-L180](../../backend/app/core/model_registry.py#L69-L180) |
| nginx | TLS、限流、安全头、SPA、WebSocket 代理 | [nginx.conf](../../frontend/nginx.conf) |
| Prometheus/Grafana | 指标、告警、看板 | docker-compose 的 `prometheus` / `grafana` |

### 2.2 一个容易忽视的边界：模型文件不在 Git 里

【代码如此】[predict.py#L175-L215](../../backend/app/core/model_engine/predict.py#L175-L215) 的注释写明：`models/*.pkl` 按 `.gitignore` 有意不入库，主模型在当前交付形态下可能加载失败，`model` 保持 `None`，随后走启发式回退。

这不是“代码坏了”，而是**开发态与生产态的刻意差异**：

- 开发/测试：缺制品 → 降级到启发式，服务仍可跑；
- 生产：缺必需制品 → 启动期审计失败，必须暴露在 `/health`（见 [main.py#L257-L282](../../backend/app/main.py#L257-L282)）。

### 自测问题

1. 如果让后端在模型文件缺失时直接启动失败，开发体验会怎样？反过来，如果生产也允许静默降级，风险是什么？
2. 为什么模型缓存键要带“模型指纹”，而不是只按输入哈希？
3. 如果把 Redis 从部署里拿掉，哪些功能会先坏？

### 动手验证

```powershell
cd E:\code\bysj
docker compose --env-file E:\secrets\bysj\.env config --services
```

只打印服务名，不启动任何容器。【未验证：需要 compose 与 env 文件在位】

---

## 3. 主链路 A：一次结构化评估（十步）

用户侧入口是 `POST /api/v1/user/data/collect`，定义在 [user_data.py#L27-L60](../../backend/app/api/v1/user_data.py#L27-L60)；路由挂在 `/api/v1` 下（[api/v1/__init__.py#L40-L49](../../backend/app/api/v1/__init__.py#L40-L49)）。

### 第 1 步：HTTP 入口与中间件

请求先经过 RequestID、指标、安全头、CORS 等中间件（[main.py#L418-L464](../../backend/app/main.py#L418-L464)）。RequestID 会写进日志与响应头，后续排查一条请求靠它串起来。

### 第 2 步：鉴权与租户

`get_current_user` 做四件事（[deps.py#L90-L123](../../backend/app/core/deps.py#L90-L123)）：

1. 解 JWT，校验 `type=access`；
2. 校验 issuer / audience；
3. 查 `jti` 是否在 Redis 黑名单（登出即失效）；
4. 查用户与租户状态。

租户隔离在 [tenant_context.py](../../backend/app/core/tenant_context.py)：普通用户跨租户访问返回 403 `TENANT_MISMATCH`，超级管理员可跨租户。

### 第 3 步：参数校验

Pydantic 模型在入口处完成类型/范围校验。非法输入在进入业务前就被拒绝，避免“脏特征”污染模型。

### 第 4 步：业务编排与问卷落库

`RiskService.assess_structured`（[risk_service_assessment.py#L117-L276](../../backend/app/services/risk_service_assessment.py#L117-L276)）负责：

- 保存结构化问卷记录；
- 组装模型特征；
- 调模型；
- 落评估、更新 latest、commit；
- commit 后异步触发预警/干预。

### 第 5 步：模型选择与加载

【代码如此】[predict.py#L175-L215](../../backend/app/core/model_engine/predict.py#L175-L215)：

- `settings.structured_default_model` 默认 `v1.23` → 加载 `structured_v1.23_external_lr`。它是 sklearn `Pipeline`，自带预处理，`primary_needs_scaler=False`。
- 若配置成 `v1.20` → 加载 `structured_logistic_regression_quick` + 单独的 `structured_scaler_v1.20`。
- 加载失败（`FileNotFoundError` / `ValueError`）→ `fallback_reason="model_load_failed: ..."`，转入启发式。

**为什么 v1.23 不要单独 scaler**：Pipeline 内部已经包含缩放步骤；再套一层 scaler 会造成“二次标准化”，输入分布被改变，模型分数漂移。

### 第 6 步：特征构建与缺失处理

【代码如此】[predict.py#L218-L245](../../backend/app/core/model_engine/predict.py#L218-L245)：

- 用 `model.feature_names_in_` 决定列顺序，而不是手写顺序；
- `_build_structured_input(raw, names, model, degradation=...)` 生成一行 DataFrame；
- v1.23 的 Pipeline 必须吃 DataFrame（列名参与预处理），传 numpy 数组会出错。

缺失字段会被记录在 `missing_fields`，并施加置信度惩罚（[predict.py#L278-L291](../../backend/app/core/model_engine/predict.py#L278-L291)）：

- 每个缺失字段扣 `_CONFIDENCE_MISSING_FIELD_PENALTY = 0.1`；
- 总惩罚封顶 `_CONFIDENCE_MAXIMUM_PENALTY = 0.3`。

**为什么只罚置信度、不直接拒绝**：筛查场景里“信息不全”仍然是有效信号，直接 422 会让用户无法得到任何提示；但必须让下游知道“这个分数不可靠”。

### 第 7 步：打分与非有限值保护

【代码如此】[predict.py#L250-L276](../../backend/app/core/model_engine/predict.py#L250-L276)：

- 概率非有限（NaN/Inf）→ 先回退启发式；
- 启发式仍非有限 → 抛 `ModelException("NON_FINITE_SCORE")`；
- 正常路径 `risk_score = round(probability * 100, 2)`。

**为什么 NaN 不能当 0 分**：0 分等于“无风险”。把数值故障翻译成“安全”，是筛查系统最危险的错误方向；宁可 5xx / 明确降级，也不能给一个假的安心结论。

### 第 8 步：阈值分级（单源）

【代码如此】[risk_thresholds.py#L15-L44](../../backend/app/core/risk_thresholds.py#L15-L44)：

```text
structured: 20 / 70 / 93 / 97
text:       20 / 40 / 60 / 80
fusion:     22 / 42 / 62 / 82
```

`score_to_level()`（[risk_thresholds.py#L113-L126](../../backend/app/core/risk_thresholds.py#L113-L126)）按 `>= critical/high/moderate/mild` 依次映射到 4/3/2/1，否则 0。

结构化阈值不是拍脑袋：注释说明它们来自 v1.23 外部校准集的分位点 p25/p50/p75/p90（20.18/69.68/92.82/97.46）。旧阈值 25/45/65/85 会把 36.5% 样本判成 critical，新阈值约 12.5%。

**为什么要单源**：同一分数在后端分级、前端配色、报告导出、告警规则里各算一遍，迟早会出现“后端说 3 级、前端画成 2 级”的事故。所以响应直接下发 `thresholds`，并用 `threshold_source` 标明是校准口径还是降级口径（[risk_thresholds.py#L58-L78](../../backend/app/core/risk_thresholds.py#L58-L78)）。

### 第 9 步：落库与 latest 并发控制

这是整个系统最值得讲的一处。

【代码如此】三件事同时存在：

1. ORM 声明部分唯一索引 `uq_risk_assessments_latest`：`(user_id) WHERE is_latest`（[models/risk.py#L53-L59](../../backend/app/models/risk.py#L53-L59)）。
2. 写入统一走 `save_latest_assessment`（[risk_assessment_latest.py#L57-L88](../../backend/app/services/risk_assessment_latest.py#L57-L88)）。
3. PostgreSQL 下先取事务级 advisory lock：`pg_advisory_xact_lock(namespace, user_id)`（[risk_assessment_latest.py#L37-L55](../../backend/app/services/risk_assessment_latest.py#L37-L55)）。

写入顺序固定为：

```text
取锁 → 把该用户旧 is_latest 置 false → 插入新行 is_latest=true → flush
```

**不这样做会怎样**：`is_latest` 的维护本质是 check-then-act。两个并发评估都先“清零旧行”，再各自插入一条 `is_latest=true`，结果同一用户出现两条“最新”。部分唯一索引会让后提交者直接撞约束（500/回滚）；而如果只加锁不加索引，应用层一旦有漏网路径（后台任务、脚本、旧代码）仍会写坏。

**为什么必须是“部分”唯一索引**：历史评估 `is_latest=false` 天然会有同一个 `user_id` 的多行；若做全表唯一，历史记录全部插不进去。

**为什么用 `flush()` 而不是 `commit()`**：锁是事务级的，提交时机必须由调用方控制，否则“评估 + 问卷 + 预警”会被拆成多个事务，破坏一致性。

### 第 10 步：响应组装与降级标记

响应会带上：

- `risk_score` / `risk_level` / `confidence`；
- `model_used` / `model_version`（降级时是 `heuristic_fallback`）；
- `missing_fields` / `defaulted_missing_fields`；
- `thresholds` / `threshold_source`（模型侧接口）；
- `population_scope`（模型侧推理服务附加）。

注意：**用户侧** `/user/data/collect` 的响应不携带阈值字典——`RiskService.assess_structured` 手工拼装的响应字段里没有 `thresholds`（[risk_service_assessment.py#L268-L278](../../backend/app/services/risk_service_assessment.py#L268-L278)），前端会用本地常量兜底。这是一个已存在的不一致点，第 10 节会展开。

### 自测问题

1. 如果去掉 `advisory lock`、只保留部分唯一索引，系统还能正确工作吗？故障会以什么形式出现？
2. 如果把 `flush()` 改成 `commit()`，哪些跨表一致性会被破坏？
3. 如果缺失字段惩罚从 0.3 改成“缺失即拒绝返回”，产品上会发生什么？

### 动手验证

```powershell
cd E:\code\bysj\backend
python -m pytest --collect-only -q -k "structured or tabular"
```

只收集用例，不执行。【未验证：需依赖与测试库可用】

---

## 4. 主链路 B：一次文本评估（十步）

文本有两条入口，最终都进 `model_engine.predict_text`：

- 模型侧：`POST /api/v1/model/predict/text`（[predict.py#L143-L212](../../backend/app/api/v1/model_predict/predict.py#L143-L212)）；
- 用户侧：`POST /api/v1/user/data/text/analyze`（[user_data.py#L98](../../backend/app/api/v1/user_data.py#L98)）。

### 第 1 步：入口、权限、限流、暂停开关

模型侧文本端点：

- 权限 `user.predict.use`；
- 限流 `20/minute`；
- `is_model_paused()` 为真时 fail-closed 返回 503（[predict.py#L143-L157](../../backend/app/api/v1/model_predict/predict.py#L143-L157)）。

**为什么暂停开关要 fail-closed**：模型异常时最怕“继续提供服务但结果不可信”。宁可整条链路停掉并明确告知，也不要让用户拿到随机分数。

### 第 2 步：文本归一化与分块

【代码如此】`predict_text`（[predict.py#L608](../../backend/app/core/model_engine/predict.py#L608)）会先做清洗；长文本走分块与概率聚合（[text_chunking.py](../../backend/app/core/model_engine/text_chunking.py) 的 `split_text_chunks` / `aggregate_chunk_probabilities`）。

### 第 3 步：模型概率

双语文本主路径是 TF-IDF + LR（模型 ID `text_improved_bilingual_model` / `text_improved_bilingual_tfidf`，见 [model_registry.py](../../backend/app/core/model_registry.py)）。

失败链【代码如此，据 predict.py 文本路径与 model_registry 注释】：

```text
双语模型 → TF-IDF/LR → 启发式情感
```

注意：仓库里 **没有 falcon 相关实现**（对 `backend/app` 全量搜索无命中）。如果你在别的文档里看到“falcon fallback”，那是对现状的错误描述；真实回退是“启发式回退 + v1.24 adapter”。

### 第 4 步：危机检测

【代码如此】[crisis_detector.py#L400-L525](../../backend/app/core/crisis_detector.py#L400-L525)：

- 关键词按类别匹配：直接自杀、间接自杀、自伤、计划、告别、无望、负担、网络黑话等；
- 匹配前做归一化（全半角、繁简、空白、标点、近义变体）；
- 命中后不是立刻判定，而是先过语境分析。

### 第 5 步：第一/第三人称、否定、引用、玩笑

【代码如此】[text_context.py#L149-L252](../../backend/app/core/text_context.py#L149-L252)：

- 引号成对 → 可能是引用；
- 否定词（不会/不想/没想过/没有/并非/不是）→ 可能是否定；
- 玩笑/歌词/假设/转述标记 → 可能只是玩梗；
- 第一人称（我/本人/自己/咱）vs 第三人称（他/她/朋友/同学/室友/家人）。

第三人称判定用的是“分句里离命中词最近的主语”（[text_context.py#L302-L311](../../backend/app/core/text_context.py#L302-L311)）：

```python
last_first = _last_self_first_person_index(prefix)
last_third = max((prefix.rfind(marker) for marker in _THIRD_PERSON_MARKERS), default=-1)
return last_third > last_first and last_third >= 0
```

**为什么费这个劲**：

- “我朋友最近很难受”不该记成用户症状（避免误报）；
- “朋友说我很难受”里离命中词最近的主语是“我”，仍算用户症状（避免漏报）。

如果只看“句子里有没有第三人称”，第二句会被错误降级。

### 第 6 步：三态门控

【代码如此】[ml_decision_thresholds.py#L41-L85](../../backend/app/core/ml_decision_thresholds.py#L41-L85)：

```text
probability < 0.30            → normal
0.30 <= probability < 0.55    → suspect（疑似，必须人工复核）
probability >= 0.55           → high_risk
```

**为什么不是二分类**：0.31 和 0.54 都被压到“高风险”会造成告警疲劳；都压到“正常”会漏掉早期信号。三态把灰区显式变成“待复核”，让系统能说“我不确定”，而不是假装确定。

### 第 7 步：文本信号融合与最高等级门控

【代码如此】[text_fusion.py#L31-L126](../../backend/app/core/model_engine/text_fusion.py#L31-L126)：

- 只有 `critical_intent=True`（带时间/计划/手段/明确意图）才允许 `risk_level=4`；
- 否则即使 `crisis_detected=True`，最高只到 3。

**为什么**：只命中“不想活了”“活着没意思”这类表达，可能是情绪宣泄；直接给 4 级会触发最高强度的人工介入与告警。把“是否带明确意图”作为升级门槛，是在“不能漏掉真危机”和“不能把每个情绪表达都当危机”之间取平衡。

### 第 8 步：复核原因

命中但语境不确定、或三态落在 suspect、或需要佐证时，会产出 `requires_human_review` 与复核原因（[crisis_detector.py#L485-L525](../../backend/app/core/crisis_detector.py#L485-L525)、[text_fusion.py#L126](../../backend/app/core/model_engine/text_fusion.py#L126)）。前端据此显示“建议人工复核”，而不是直接下结论。

### 第 9 步：落库

两条路径不一样：

- 用户侧 `analyze_text`：用 `sentiment_score * 100` 合成 `risk_score` 再落库（[user_data_service.py#L262-L304](../../backend/app/services/user_data_service.py#L262-L304)）。
- 模型侧 `save_assessment_result`：只有 `risk_score` 非空才落库；为空则跳过并记日志（[_common.py#L98-L117](../../backend/app/api/v1/model_predict/_common.py#L98-L117)）。

> **【推断】** 用户侧之所以要合成，是因为 `predict_text` 的某些子路径并不保证返回 `risk_score`；模型侧没有这层合成，因此“文本端点是否总能落库”取决于子路径。建议用一次真实 `/predict/text` 请求验证，不要只凭代码下结论。

### 第 10 步：响应与阈值元数据

模型侧文本响应会带 `text_decision_thresholds`（由 `predict_text` 写入，见 [predict.py#L888](../../backend/app/core/model_engine/predict.py#L888)），以及阈值来源标记（[ml_decision_thresholds.py#L49](../../backend/app/core/ml_decision_thresholds.py#L49)）。这让前端能区分“这是校准阈值”还是“这是降级兜底阈值”。

### 自测问题

1. 如果把三态改成二分类（0.55 一刀切），线上会发生哪两类错误？各由谁承担成本？
2. 如果取消 `critical_intent` 门控，让所有 `crisis_detected` 都到 4 级，预警系统会发生什么？
3. 如果第三人称判定改成“句子里出现第三人称就降级”，“朋友说我很难受”会被怎么处理？

### 动手验证

```powershell
cd E:\code\bysj\backend
python -m pytest --collect-only -q -k "crisis or text_context or text_fusion"
```

这条命令能看到危机/语境/融合相关的测试分布；想进一步验证，可挑其中一个用例单独执行（只读测试库）。【未验证：用例名以实际收集结果为准】

---

## 5. 多模态融合与降级

### 5.1 融合链路做什么

`POST /api/v1/model/predict/fusion` → `ModelPredictService` → [services/model_predict/fusion.py#L55](../../backend/app/services/model_predict/fusion.py#L55) → `FusionEngine`。

【代码如此】`FusionEngine`（[fusion_engine.py](../../backend/app/ml/fusion_engine.py)）：

- 各模态有权重；
- 缺失模态时按剩余权重重新分配（`redistribute_weights`，[fusion_engine.py#L116-L140](../../backend/app/ml/fusion_engine.py#L116-L140)）；
- 置信度参与权重调整；
- 输出使用的/缺失的模态、分量分数、融合置信度。

**为什么缺失模态要重分配而不是补 0**：补 0 会把“没测”当成“没问题”，直接把融合分拉低。重分配等价于“只用现有证据判断”，并在响应里显式标记缺失，让下游知道证据不全。

### 5.2 优先级规则：一个已知的不一致

【代码如此】[fusion_priority_engine.py#L18-L90](../../backend/app/ml/fusion_priority_engine.py#L18-L90)：

- 规则 1：文本 `crisis_detected=True` → 融合等级强制 4；
- 规则 2：结构化与文本等级都 ≥3 → 升级到 3。

问题在于：规则 1 **只看 `crisis_detected`，不看 `critical_intent`**。而文本端点对“非 critical 的危机”封顶 3（[text_fusion.py#L80-L85](../../backend/app/core/model_engine/text_fusion.py#L80-L85)）。于是同一段文本：

- 走文本端点 → 3 级；
- 走融合端点 → 4 级。

这是口径不一致，不是笔误。第 10 节把它列为已知弱点。

### 5.3 降级矩阵

| 失效点 | 退到什么 | 用户会看到 |
| --- | --- | --- |
| v1.23 模型文件缺失/加载失败 | 启发式 `_structured_heuristic_fallback` | `model_used=heuristic_fallback`、`threshold_source=fallback`、置信度下降 |
| 模型产出 NaN/Inf | 先启发式；仍非有限则 503 | 明确错误，而不是 0 分 |
| 文本双语模型失败 | TF-IDF/LR → 启发式情感 | 分数可用但置信度/来源不同 |
| 生理模型缺失 | 跳过该模态，融合权重重分配 | 响应标记缺失模态 |
| v1.24 adapter 不可用 | 保留基础分，跳过调整 | `adapter_available=false` / 计数器 miss |
| 推理超时（默认 5s） | 503 + 熔断器 | “稍后重试”，不返回假结果 |
| 模型暂停开关打开 | 503（fail-closed） | “服务已暂停” |

【代码如此】超时与熔断在 [inference.py](../../backend/app/services/model_predict/inference.py)（`ml_inference_timeout=5s`）；adapter 在 [predict.py#L564-L605](../../backend/app/core/model_engine/predict.py#L564-L605)，输出 `adjusted_score` / `adjusted_delta` / `adjusted_safe_label` / `adapter_available` / `adapter_version`。

### 5.4 前端怎么展示“这是降级结果”

【代码如此】前端优先读响应里的 `thresholds` 与 `threshold_source`（[modelApi.ts](../../frontend/src/api/modelApi.ts)）；结果面板在缺失时回退本地常量（[riskFormatters.ts](../../frontend/src/utils/riskFormatters.ts)）。降级时还应展示模型来源/置信度，而不是只画一个颜色条。

> 现状是：**用户侧结构化接口不返回 thresholds**，所以那条路径实际一直用前端常量。前后端数值目前一致（20/70/93/97），但这是“双副本”，不是单源。

### 自测问题

1. 如果融合时把缺失模态补 0，什么样的用户会被系统性低估？
2. 如果 `FusionEngine` 的权重总和不为 1，会发生什么？代码里有防护吗？
3. 如果前端不展示 `threshold_source`，运维如何发现“这次是降级结果”？

### 动手验证

```powershell
cd E:\code\bysj\backend
python -c "from app.ml.fusion_engine import FusionEngine; e=FusionEngine(); print(e.weights); print(e.redistribute_weights({'text','structured'}))"
```

观察权重和缺失模态重分配结果。【未验证：需依赖可用】

---

## 6. 横切关注点

### 6.1 鉴权与租户隔离

- JWT access/refresh，claims 含 `sub/role/tenant_id/type/jti/iss/aud`；
- 登出/刷新会把旧 `jti` 写进 Redis 黑名单，`get_current_user` 每次校验（[deps.py#L112-L123](../../backend/app/core/deps.py#L112-L123)）；
- 黑名单不可用时 **fail-closed**（拒绝请求），而不是放行；
- 普通用户跨租户 → 403；超级管理员例外（[tenant_context.py](../../backend/app/core/tenant_context.py)）。

**为什么黑名单故障要拒绝**：放行等于“登出可以被绕过”，在心理健康数据场景不可接受。

### 6.2 幂等

- 预警通知有 `uq_warning_notifications_assessment`（`risk_assessment_id IS NOT NULL` 的部分唯一索引），同一评估最多一条通知（[init_db.py#L65-L73](../../backend/scripts/init_db.py#L65-L73)）；
- 干预有 `uq_intervention_active` 类约束（迁移 `r2a3b4c5d6e7_add_intervention_active_unique.py`）；
- 金丝雀有 `uq_canary_records_single_running`（同一 route_prefix 只能有一个 running）。

**为什么要数据库约束而不是应用层 if**：应用层判断在并发/重试下会失效；约束是最后一道防线。

### 6.3 限流

- 应用层：模型预测端点 `20/minute`（[predict.py#L96](../../backend/app/api/v1/model_predict/predict.py#L96)、[#L146](../../backend/app/api/v1/model_predict/predict.py#L146)）；
- nginx 层：普通 API `10r/s`、登录 `10r/m`、刷新 `20r/m`、健康检查 `30r/m`（[nginx.conf#L5-L12](../../frontend/nginx.conf#L5-L12)）。

**为什么两层都要**：应用层限流保护模型与数据库；nginx 层在应用挂掉时仍能挡住打爆入口的流量。

### 6.4 可观测性

- RequestID 贯穿日志与响应；
- Prometheus 指标中间件（[main.py#L462-L464](../../backend/app/main.py#L462-L464)）；
- 推理指标 `track_model_inference`；
- 静默降级显式记录 `record_silent_degradation`（例如实验模型不可用）；
- 告警与 Grafana 看板由 compose 中的 Prometheus/Grafana 提供；
- Sentry 通过 CSP 的 `connect-src` 放行。

**为什么强调“静默降级也要记录”**：降级本身可接受，悄悄降级不可接受——否则线上分数整体偏移也没人知道。

### 6.5 配置校验与 fail-fast

【代码如此】[config.py#L328-L500](../../backend/app/core/config.py#L328-L500) 的生产校验包括：

- 生产禁止 SQLite；
- JWT secret 长度/熵；
- `JWT_ISSUER` / `JWT_AUDIENCE` 必填；
- `PASSWORD_RESET_BASE_URL` 必须 https；
- `MODEL_BERT_REVISION` 必须是 40 位 commit hash；
- CORS 不能通配；
- PII/指标/告警相关密钥必填。

**为什么在启动期炸而不是运行时**：这些问题一旦漏到线上，往往是“token 可跨服务重放”“重置链接明文传输”这类系统性风险；启动失败比带病运行安全。

### 6.6 制品校验

【代码如此】[model_registry.py#L69-L180](../../backend/app/core/model_registry.py#L69-L180)：

- `DEPLOYMENT_MANIFEST.json`，schema `dws-deployment-artifacts/v1`；
- 每条制品记录 bytes + sha256；
- 启动期 `audit_deployment_artifacts` 返回 `present/missing/hash_mismatch/unverified/manifest_status`；
- 生产缺必需制品 → 启动失败；开发/测试 → 降级并在 `/health` 暴露。

**为什么要 sha256**：文件名对不代表内容对。模型被替换/截断/版本错配时，只有哈希能发现。

### 自测问题

1. 如果 Redis 黑名单查询失败时选择“放行”，攻击者能做什么？
2. 如果只在应用层限流、不在 nginx 限流，应用被打挂时会发生什么？
3. 如果制品清单缺失但文件都在，系统应该“放行”还是“标记 unverified”？为什么？

### 动手验证

```powershell
curl -s http://127.0.0.1:8001/health
```

看 `deployment.model_artifacts` 的 present/missing/hash_mismatch 字段。【未验证：需后端已启动】

---

## 7. 数据层

### 7.1 核心表

【代码如此】[models/risk.py](../../backend/app/models/risk.py)：

- `risk_assessments`：`user_id`、`tenant_id`、`assessment_type`（structured/text/physiological/fusion）、`risk_score`、`risk_level`、`confidence`、`model_used`、`model_version`、特征/因子快照、`is_latest`、`created_at`、复核字段。
- `warning_notifications`：与 `risk_assessment_id` 关联，部分唯一索引防重复。

其他相关表：`users`、`tenants`、`interventions`、`canary_records`、`review_tasks`、`audit_logs` 等（按迁移与模型文件为准）。

### 7.2 三个必须记住的约束

| 约束 | 定义 | 解决什么 |
| --- | --- | --- |
| `uq_risk_assessments_latest` | `(user_id) WHERE is_latest` | 每用户只能一条最新评估 |
| `uq_warning_notifications_assessment` | `(risk_assessment_id) WHERE risk_assessment_id IS NOT NULL` | 同一评估只发一条预警 |
| `uq_canary_records_single_running` | `(COALESCE(route_prefix,'')) WHERE status='running'` | 同一路由只能有一个运行中的金丝雀 |

三条都在 [init_db.py#L56-L83](../../backend/scripts/init_db.py#L56-L83) 的 `EXPECTED_INDEXES` 里被自检。

### 7.3 迁移链

- `backend/alembic/versions` 下约 21 个迁移（以目录实际文件为准）；
- 最近的几条：`m1a2b3c4d5e6_add_is_latest_partial_unique.py`、`n2b3c4d5e6f7_add_canary_single_running_unique_index.py`、`r2a3b4c5d6e7_add_intervention_active_unique.py`。

**迁移与 ORM 的同步**：新库用 `Base.metadata.create_all` 建表时，ORM 的 `__table_args__` 已经包含索引；迁移则负责旧库补齐。两边写同一份约束，是刻意的“双保险”。

### 7.4 `init_db.py` 与 Alembic 的关系

【代码如此】[init_db.py](../../backend/scripts/init_db.py)（R10 起）：

- **全新空库**：直接 `alembic upgrade head` 建表并写版本号，迁移链自证；
- **已有版本号**：`alembic upgrade head` 应用后续迁移；
- **旧 head（`s3b4c5d6e7f8`）**：旧迁移已归档到 `alembic/legacy_versions/`，
  任何 alembic 命令都会 `Can't locate revision`，脚本以退出码 2 提示先跑
  [stamp_baseline.py](../../backend/scripts/stamp_baseline.py)，**不自动 stamp**；
- **有表但无 `alembic_version`**：显式 `[LEGACY FALLBACK]` → `create_all` +
  `alembic stamp head`（只补缺失表，不改既有表结构）；
- `ensure_default_tenant`：幂等插入默认租户 `id=1 / code=default`（[#L98-L125](../../backend/scripts/init_db.py#L98-L125)）；
- 默认只读自检，**绝不执行 DDL**；
- 只有 `--repair-drift` 才允许幂等补建，且只对 `auto_repair=True` 的索引（目前是金丝雀那条）生效，补建前还要确认没有重复 RUNNING 行。

**为什么空白库要跑迁移而不是 `create_all + stamp head`**：R10 之前迁移链首条
`eab25055097a` 的 `upgrade()` 是空的，空库 `upgrade head` 不建表（断在第 2 条
`5f2c9d3a1b7e` 的 `users` 外键），只能靠 `create_all` 兜底 —— 迁移链无法自证。
现在 `0001_baseline_schema` 是**一次性静态快照**（39 张表、全部索引与约束，
不 `import app.*`），空库执行 `alembic upgrade head` 即得全部结构，
`alembic check` 还能持续证明「模型 == 库」。

**旧库为什么要单独 stamp**：旧 22 条迁移只读归档、不参与 `version_locations`，
旧 revision 已不在 revision map 中。`stamp_baseline.py` 先做只读结构比对
（表集合 / 关键列 / 可空性 / 索引名），一致才 `alembic stamp --purge`；
它只改写 `alembic_version`，不执行 DDL、不动业务数据。结构不一致时拒绝并输出差异。

**为什么默认自检不修**：自动 DDL 在生产是高风险操作；先报告漂移、由人确认，再执行修复。

### 自测问题

1. 如果空白库仍走 `create_all + stamp head`，迁移链还能证明「库结构由迁移产生」吗？
2. 旧库直接 `alembic upgrade head` 会发生什么？为什么必须先用 `stamp_baseline.py`？
3. 如果 `is_latest` 用普通唯一索引（不带 WHERE），历史评估还能插入吗？
4. 如果 `init_db.py` 默认就自动修复所有漂移，风险是什么？

### 动手验证

```powershell
cd E:\code\bysj
git log --oneline -8 -- backend/alembic/versions
```

看迁移演进顺序；再对照 `init_db.py` 的 `EXPECTED_INDEXES` 理解“为什么最后几条都在加唯一约束”。

---

## 8. 部署拓扑

### 8.1 compose 里的九个服务

【代码如此】[docker-compose.yml](../../docker-compose.yml)：

| 服务 | 作用 | 启动依赖 |
| --- | --- | --- |
| `postgres` | 业务库 | — |
| `redis` | 缓存/限流/broker/黑名单 | — |
| `alembic_migrate` | 跑 `scripts/init_db.py` | postgres healthy |
| `backend` | FastAPI，映射 `127.0.0.1:8001:8000` | migrate 完成 |
| `celery_worker` | 异步任务 | backend healthy |
| `celery_beat` | 定时任务 | backend healthy |
| `frontend` | nginx + 静态资源，80/443 | backend healthy |
| `prometheus` | 指标采集 | — |
| `grafana` | 看板/告警 | — |

关键环境变量（backend）：`APP_ENV=production`、`STRUCTURED_DEFAULT_MODEL=v1.23`、`STRUCTURED_EXPERIMENTAL_ENABLED=false`、`MODEL_DIR=/app/models`、`JWT_ISSUER/AUDIENCE`、`MODEL_BERT_REVISION`（40 位 commit）、`PASSWORD_RESET_BASE_URL` 必须 https。

### 8.2 启动顺序

```text
postgres/redis healthy
      ↓
alembic_migrate（建表/迁移/默认租户）
      ↓
backend（配置校验 → 制品审计 → 后台预热模型 → 健康监测 → 金丝雀监测）
      ↓
celery_worker / celery_beat / frontend
```

【代码如此】[main.py#L159-L394](../../backend/app/main.py#L159-L394) 的 lifespan：

- 启动期先做配置校验与制品审计；
- `model_preload` 被放到后台任务（`app.state._model_preload_task`），不阻塞启动；
- 启动健康监测、事件总线、金丝雀 fallback monitor。

**为什么模型预热不阻塞启动**：容器编排需要快速通过健康检查；把重加载放后台，配合 `/health/startup` 报告进度，比“启动卡 60 秒”更可控。

### 8.3 健康检查分层

【代码如此】[main.py#L571-L665](../../backend/app/main.py#L571-L665)：

- `/health`：详细状态，含依赖与制品信息（本地/内网用）；
- `/health/live`：纯存活，无 I/O；
- `/health/ready`：读缓存，不阻塞；
- `/health/startup`：启动流程是否完成。

【代码如此】[nginx.conf#L154-L170](../../frontend/nginx.conf#L154-L170) 对外只代理 `/health/live`。

**为什么**：详细健康检查会泄露依赖拓扑、制品缺失、版本等信息；对外只需要“活着”。

### 8.4 nginx 路由

【代码如此】[nginx.conf](../../frontend/nginx.conf)：

- 80 → 443 301；
- TLS 1.2/1.3，HSTS、CSP、X-Frame-Options、nosniff；
- `/assets/` 长缓存；
- SPA `try_files $uri $uri/ /index.html`；
- `/api/` → `backend:8000`；
- `/api/v1/auth/` 与刷新单独限流；
- `/ws` WebSocket 代理，600s 超时；
- `/health` 只放行 `/health/live`。

### 8.5 生产 vs 开发差异

| 项 | 生产 | 开发/测试 |
| --- | --- | --- |
| 数据库 | PostgreSQL（禁止 SQLite） | SQLite 可用 |
| 模型制品 | 必需，缺失即启动失败 | 允许缺失，降级 + `/health` 暴露 |
| 实验模型 | `STRUCTURED_EXPERIMENTAL_ENABLED=false` | 可按需打开 |
| 密钥 | 强校验，弱值启动失败 | 允许测试密钥 |
| 健康检查 | 对外只 live | 可用详细 `/health` |
| 限流 | nginx + 应用双保险 | 视本地配置 |

### 自测问题

1. 如果 backend 在模型预热完成前就标记 healthy，会有什么请求问题？
2. 如果对外暴露详细 `/health`，攻击者能获得哪些信息？
3. 如果把 `alembic_migrate` 改成 backend 启动时自动迁移，会引入什么并发风险？

### 动手验证

```powershell
cd E:\code\bysj
docker compose ps
curl -k -s https://localhost/health/live
```

只读查看容器状态与存活探针。【未验证：需栈已启动且证书可用】

---

## 9. 测试体系

### 9.1 分层

【代码如此】`backend/tests` 下约 200 个测试文件、近 3000 个 `test_*` 定义（粗统计，含参数化）。

- **unit**：阈值映射、危机语境、特征构建、工具函数；
- **api**：鉴权、权限、限流、端点响应、落库副作用；
- **ml**：模型加载/回退/非有限值、融合权重、adapter；
- **integration/e2e（前端）**：Playwright 的 13 个 spec（`frontend/e2e/`：auth、assessment、core-flows、role-*、ui-baseline 等）。

前端单元测试：`package.json` 有 `vitest` 脚本，但 `frontend/src` 下未发现 `*.spec.ts`【代码如此，按当前目录扫描】。也就是说前端主要靠 e2e 兜底，纯函数/组件级覆盖较弱。

### 9.2 conftest 的 portal 生命周期

【代码如此】[conftest.py#L485-L547](../../backend/tests/conftest.py#L485-L547)：

- `app_lifespan` 是 **session scope**：整个测试会话只进一次 lifespan；
- 原因写在 docstring 里：历史上有 2118+ 用例，每个用例都 startup 会耗尽 Windows 页面文件（WinError 1455），且 `model_engine` 重复 preload 会挂起；
- 会话启动时等 `app.state._model_preload_task`（最多 90s）；
- 再预热一次文本推理，避免首个预测用例在覆盖率插桩下超过 5s 超时；
- 每个用例新建 `TestClient`，但复用同一个 portal（`test_client.portal = app_lifespan`），避免用例提前关闭共享 portal 导致后续 `RuntimeError: This portal is not running`；
- 模块级 `TestClient` 也被绑定到会话 portal（兼容历史写法）。

**为什么值得单独讲**：这不是“测试技巧”，而是“模型服务有重初始化成本”的直接证据。理解这一点，你就能理解生产里为什么也要后台预热。

### 9.3 故意没有自动化覆盖的路径

【推断】以下路径在 SQLite 测试环境下很难真实覆盖：

- PostgreSQL 事务级 advisory lock（SQLite 分支是空实现，[risk_assessment_latest.py#L37-L55](../../backend/app/services/risk_assessment_latest.py#L37-L55)）；
- 真实并发写入下的 partial unique index 冲突；
- nginx 限流/TLS/CSP（需要真实栈）；
- 生产启动 fail-fast（需要构造非法配置）；
- 真实模型制品哈希（需要完整制品）。

这些通常靠集成环境/手工验证，读代码时要意识到“测试绿了”不等于“生产路径都验过”。

### 自测问题

1. 如果 conftest 改成 function-scope lifespan，Windows 上最可能出现什么错误？
2. 为什么“每个用例新 TestClient、但共享 portal”比“每个用例新 portal”更稳？
3. 如果只跑 SQLite 测试，`is_latest` 的并发问题能被发现吗？

### 动手验证

```powershell
cd E:\code\bysj\backend
python -m pytest --collect-only -q | Measure-Object -Line
```

只统计收集到的用例行数，不执行测试。【未验证：输出格式随 pytest 版本变化】

---

## 10. 已知弱点与边界

这一节是“诚实清单”。读懂它们，比多背几个模块名更有价值。

### 10.1 融合优先级与文本端点口径（R02 已统一）

【已修复，2026-12】修复前：[fusion_priority_engine.py](../../backend/app/ml/fusion_priority_engine.py) 规则 1 只看 `crisis_detected` 就升 4；[text_fusion.py](../../backend/app/core/model_engine/text_fusion.py) 要求 `critical_intent` 才允许 4。后果是同一段“非 critical 危机”文本，文本端点给 3、融合端点给 4。

现行口径（D1）：[fusion_priority_engine.py#L59-L80](../../backend/app/ml/fusion_priority_engine.py#L59-L80) 的规则 1 按 `critical_intent` 分流——

- `critical_intent=True`：4 级、`crisis_override=True`、复核原因 `crisis_override`，分数下限 90；
- `critical_intent=False`（含字段缺失且无需佐证）：封顶 3 级、`crisis_override=False`，复核原因追加 `crisis_low_confidence`，分数只抬到融合 high 档（62），不进入 critical 区间；
- `critical_intent` 缺失时按 `requires_corroboration` 取反，与 [text_fusion.py#L106-L119](../../backend/app/core/model_engine/text_fusion.py#L106-L119) 一致；两者都缺失时保守取 False，不默认 True。

融合响应与 `fusion_detail` 同时下发 `critical_intent` / `crisis_override` / `review_triggers`（[fusion.py#L180-L190](../../backend/app/core/model_engine/fusion.py#L180-L190)），不再出现“未 critical 却 override=True”。回归见 `tests/unit/test_r02_crisis_grading_alignment.py` 与 `tests/ml/test_fusion_priority_engine.py::TestRule1CriticalIntentMatrix`。

### 10.2 前端仍保留阈值副本

【代码如此】后端注释明确说“前端不得再保留阈值副本”（[risk_thresholds.py#L55-L58](../../backend/app/core/risk_thresholds.py#L55-L58)），但前端 [riskFormatters.ts](../../frontend/src/utils/riskFormatters.ts) 仍有 `STRUCTURED_RISK_THRESHOLDS`。当前数值一致，但这是双副本：后端调阈值而前端没跟上时，会出现“分级正确、颜色错误”。

根因之一是用户侧 `/user/data/collect` 不返回 `thresholds`，前端只能兜底。【R03 已修复，2026-12】`assess_structured` 现在随响应下发 `thresholds`（mild/moderate/high/critical）与 `threshold_source`，正常、降级与字段缺失三条路径都有值且来源与实际分级一致（见 [risk_service_assessment.py](../../backend/app/services/risk_service_assessment.py) 的 `assess_structured`）。前端删除本地副本属于前端任务，不在本次后端范围。

### 10.3 开发态默认走启发式

【代码如此】`models/*.pkl` 不入库（[predict.py#L175-L215](../../backend/app/core/model_engine/predict.py#L175-L215) 注释），本地 clone 后很可能没有主模型，结构化评估默认是 `heuristic_fallback`。这意味着：

- 本地看到的分数分布 ≠ 生产；
- 你在本地调阈值，可能调的是启发式口径，不是 v1.23 口径。

### 10.4 文本落库依赖 `risk_score` 是否存在

【推断/未验证】模型侧 `save_assessment_result` 在 `risk_score is None` 时跳过落库（[_common.py#L98-L117](../../backend/app/api/v1/model_predict/_common.py#L98-L117)）。用户侧则用 `sentiment_score * 100` 合成。两条路径语义不同：一个是“风险分”，一个是“情感分转百分比”。这会导致文本评估的分数口径不统一。

### 10.5 缺失字段只罚置信度，不改变分级

【代码如此】缺失惩罚封顶 0.3，`risk_score` 仍按阈值分级。也就是说“信息严重不全”仍可能输出 3/4 级（只是置信度低）。系统没有“证据不足，拒绝定级”的统一出口（除了路由层的 `insufficient_information` 分支）。

### 10.6 阈值外推风险

结构化阈值锚定在 v1.23 校准集的 p25/p50/p75/p90。如果线上人群分布漂移（例如从大学生扩展到全年龄），分位点不再成立，阈值会系统性偏松或偏严。系统有漂移监测/金丝雀，但阈值本身不会自动重标定。

### 10.7 跨语种能力有限

【推断】文本主路径是中文/英文双语 TF-IDF/LR；其他语种很可能落到启发式情感或低质量特征。危机关键词表也以中英为主。没有看到多语种危机词库或跨语种模型的证据。

### 10.8 BERT 路径与部分制品不可用

【代码如此】[model_registry.py](../../backend/app/core/model_registry.py) 注释说明 `text_bert_classifier` 已移除、`models/keras/` 融合权重不在交付镜像内。相关 ID 保留是为了兼容历史引用，不代表生产可用。

### 10.9 SQLite 测试覆盖不到 PG 并发语义

见 9.3。`is_latest` 的锁与部分唯一索引在 SQLite 下是“降级验证”，不能证明生产并发安全。

### 自测问题

1. 如果要修复 10.1 的口径不一致，你会改融合层还是文本层？各自影响哪些调用方？
2. 如果要把前端阈值副本删掉，用户侧接口需要补什么字段？会不会破坏兼容？
3. 如果人群分布漂移，应该自动重标定阈值还是人工审批？为什么？

### 动手验证

```powershell
cd E:\code\bysj
Select-String -Path backend\app\ml\fusion_priority_engine.py -Pattern "crisis_detected|critical_intent"
Select-String -Path backend\app\core\model_engine\text_fusion.py -Pattern "critical_intent"
```

两处对照，能亲眼看到“融合看 crisis、文本看 critical_intent”的差异。

---

## 11. 面试讲解版

### 11.1 三分钟版本

**第一段：问题与约束（40 秒）**

“这是一个心理健康风险筛查系统。输入是结构化问卷和自由文本，输出是 0–100 的风险分和 1–4 级风险。它有三个硬约束：高风险不能漏、低风险不能被大量误报、历史评估不能被并发写坏。所以系统里很多设计不是‘为了优雅’，而是为了这三个约束。”

**第二段：设计与取舍（100 秒）**

“主链路是：入口 → JWT + 租户 → 校验 → 模型加载 → 特征构建 → 打分 → 阈值分级 → 落库 → 异步预警 → 响应。

几个关键取舍：

1. **阈值单源**：结构化 20/70/93/97 只在一个模块定义，响应把 `thresholds` 和 `threshold_source` 一起下发，避免前后端漂移。
2. **latest 用锁 + 部分唯一索引**：`is_latest` 是 check-then-act，并发会写出两条最新；PostgreSQL 用事务级 advisory lock 串行化，数据库再用 `WHERE is_latest` 的部分唯一索引兜底。部分索引是因为历史行共享 user_id。
3. **文本三态而不是二分类**：0.30 以下正常、0.30–0.55 疑似待复核、0.55 以上高风险。灰区显式暴露，减少误报和漏报。
4. **危机分级看意图**：命中关键词不一定到 4 级，只有带时间/计划/手段/明确意图的 `critical_intent` 才允许 4，否则封顶 3。
5. **降级要显式**：模型缺失走启发式，但响应带 `model_used` 和 `threshold_source`；NaN 不能当 0 分，宁可 503。”

**第三段：验证（40 秒）**

“验证上，后端有 unit/api/ml 分层，测试用 session-scoped lifespan 避免重复加载模型；前端有 Playwright e2e。生产用 compose 起 PG/Redis/迁移/后端/Celery/nginx/Prometheus/Grafana，启动期做配置校验和制品 sha256 审计，对外只暴露 `/health/live`。”

### 11.2 最容易被追问的 8 个问题

1. **为什么 `is_latest` 不直接用 `MAX(created_at)` 查询？**
   每次查询都要 GROUP BY/子查询，评估量大时慢；`is_latest` 是物化标记，配部分唯一索引还能保证唯一性。

2. **advisory lock 用事务级还是会话级？为什么？**
   事务级（`pg_advisory_xact_lock`），随事务提交/回滚自动释放，不会因为异常漏解锁。

3. **部分唯一索引具体怎么写？**
   `CREATE UNIQUE INDEX ... ON risk_assessments(user_id) WHERE is_latest`。只约束最新行，历史行不受影响。

4. **为什么文本要三态？二分类不行吗？**
   灰区被强行归类必然制造误报或漏报；三态把不确定性交给人工复核。

5. **危机命中为什么不直接 4 级？**
   情绪表达、引用、玩笑、第三人称都可能命中；`critical_intent` 才代表明确危险意图，避免告警疲劳。

6. **模型加载失败怎么办？**
   结构化走启发式，文本走 TF-IDF/启发式情感；响应标记降级来源。生产缺必需制品则启动失败。

7. **NaN 为什么不能当 0？**
   0 等于“无风险”，会把数值故障翻译成安全结论；代码选择回退或抛错。

8. **阈值为什么是 20/70/93/97？**
   来自 v1.23 外部校准集的分位点 p25/p50/p75/p90；旧阈值会把 36.5% 判成 critical，新阈值约 12.5%。

---

## 12. 学习路径

按顺序读，别一上来啃 `predict.py`（它很大）。

| 顺序 | 文件 | 读什么 | 预计 |
| --- | --- | --- | --- |
| 1 | [backend/app/api/v1/__init__.py](../../backend/app/api/v1/__init__.py) | 路由怎么聚合，先建立 URL → 模块的地图 | 10 分钟 |
| 2 | [backend/app/api/v1/model_predict/predict.py](../../backend/app/api/v1/model_predict/predict.py) | 四个预测端点、权限、限流、暂停开关、错误映射 | 20 分钟 |
| 3 | [backend/app/services/risk_service_assessment.py](../../backend/app/services/risk_service_assessment.py) | 用户侧结构化编排：问卷 → 特征 → 模型 → 落库 → 异步告警 | 30 分钟 |
| 4 | [backend/app/core/model_engine/predict.py](../../backend/app/core/model_engine/predict.py) | 只读结构化（L111–L330）与文本（L608–L880）两段，跳过实验分支 | 60 分钟 |
| 5 | [backend/app/core/risk_thresholds.py](../../backend/app/core/risk_thresholds.py) + [ml_decision_thresholds.py](../../backend/app/core/ml_decision_thresholds.py) | 两套阈值体系：分数分级 vs 概率三态 | 20 分钟 |
| 6 | [backend/app/core/crisis_detector.py](../../backend/app/core/crisis_detector.py) + [text_context.py](../../backend/app/core/text_context.py) | 归一化、语境、第一/第三人称、critical_intent | 40 分钟 |
| 7 | [backend/app/services/risk_assessment_latest.py](../../backend/app/services/risk_assessment_latest.py) + [models/risk.py](../../backend/app/models/risk.py) | latest 并发控制与部分唯一索引 | 20 分钟 |
| 8 | [backend/scripts/init_db.py](../../backend/scripts/init_db.py) + [docker-compose.yml](../../docker-compose.yml) + [frontend/nginx.conf](../../frontend/nginx.conf) | 建库/迁移、启动顺序、健康检查与路由 | 30 分钟 |

如果只有 30 分钟：读 1、3、5。这三份能让你讲清“请求怎么进来、分数怎么分级、为什么不会写坏 latest”的主干。

---

## 附：一句话记住每个“为什么”

- 阈值单源：防止前后端各算一套，出现“分级对、颜色错”。
- latest 锁 + 部分唯一索引：check-then-act 在并发下必然写出两条最新。
- 第一/第三人称：避免把“朋友的症状”记成用户症状，也避免把“朋友说我”漏掉。
- 三态：灰区显式交给人工，而不是假装确定。
- critical_intent 门控：关键词命中 ≠ 明确危险意图，防止告警疲劳。
- NaN 抛错：数值故障不能翻译成“无风险”。
- commit 后再触发告警：异步任务用新 session，commit 前看不到数据。
- 制品 sha256：文件名对不代表内容对。
- 对外只暴露 `/health/live`：详细健康信息是攻击面。
