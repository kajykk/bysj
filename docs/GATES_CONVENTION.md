# 闸门 AST 化约定（GATES_CONVENTION）

> 2026-12-02 新建（ROADMAP W2-1a）。守门测试：[backend/tests/test_gate_convention.py](../backend/tests/test_gate_convention.py)。
> 本文档是「测试如何断言源码」的唯一约定入口；历史过程记录见 CHANGELOG ROUND 条目与 archive/。

## 1. 背景：闸门为什么需要现代化

后端测试用「读源码文本断言」防行为回退（`read_text` 后 `assert "..." in src`）。2026-12-02 实测：

| 指标 | 实测值 | 说明 |
|---|---|---|
| test_*.py 文件总数 | 422 | tests/**/test_*.py |
| 含 read_text 的测试文件 | 68 | 16% |
| read_text 调用总数 | **464** | 棘轮基线，只许降 |
| 其中 AST 直连形态 `ast.parse(read_text(...))` | 50 | 合法新形态 |
| `ast.parse(` 总出现次数 | 178 | AST 化存量基础（含两步式 `src = read_text(...)` → `ast.parse(src)`） |
| 对被测源码的行号锚点 | **0** | 历史行号锚已在历轮 ROUND 中符号化（普查方法见 §4） |

read_text 锚点最重的目标文件（拆分前必须先符号化，W2-1b/c 前置）：

| 被测文件 | 被锚次数（p2_11 内字符串字面量统计） |
|---|---|
| `app/core/ws.py` | 19 |
| `app/core/model_engine/predict.py` | 17 |
| `app/api/v1/alerts/__init__.py` | 9 |
| `app/tasks/scheduler.py` | 9 |

> 研究笔记（2026-11-29 backend.md §6 O3）曾称「p2_11 是行号锚点重灾区」，经 2026-12-02 普查修正：
> p2_11 的 189 处 read_text 中 splitlines/数字行索引为 0；全仓 40 处 `split(...)[N]` 形态命中
> 全部是运行期数据解析（CSV 字段、CSP 头、pytest 输出行、AST 导入名 `a.name.split(".")[0]`），
> 不作用于被测源码。真正的形态锁定来源是**子串断言**（464 处的主体）。

## 2. 三条约定

1. **新闸门一律 AST/语义级**。新增对源码的断言用 `ast.parse` 后断言节点（导入、调用、
   装饰器、ExceptHandler 等），或对可导入符号做行为级断言。先例：
   - `backend/scripts/detect_circular_imports.py`（AST 建模依赖图）
   - `backend/tests/test_p2_11_round11.py:404/414`（`ast.ExceptHandler` 断言）
   - `backend/tests/test_p2_11_round11.py:1827/1896`（Import 节点名收集 `a.name.split(".")[0]`）
2. **存量子串锚「触碰即改」棘轮**：不改不动、保持绿色；一旦改到某个被测文件，
   必须同时把指向它的 read_text 子串断言升级为 AST/语义级。
3. **行号锚点禁止新增**：不得对被测源码 `splitlines()[N]` / `split("\n")[N]` 取行断言。
   守门测试强制为 0（检测器只追踪 read_text 结果变量的直接行号索引，函数参数/容器间接
   传递为已知保守缺口，靠 review 补位）。

## 3. 棘轮机制

`backend/tests/test_gate_convention.py` 两个守门测试：

- `test_read_text_ratchet_only_decreases`：read_text 总数 ≤ `BASELINE_READ_TEXT`（当前 464）。
  - **降档流程**：删除性重构使总数下降后，把新数写进 `BASELINE_READ_TEXT` 并记 CHANGELOG
    （格式：`W2-1a 棘轮 464 → N（重构 xx 文件，子串锚升级 AST M 处）`）。
  - **升档被禁止**：新增源码文本断言必须走 AST 路线；PR 中守门红即拒绝。
- `test_no_line_number_anchors_on_tested_source`：行号锚点 = 0（检测器双向自检通过：
  合成行号锚样例可抓到；运行期数据解析不误报）。

## 4. 普查方法（可复现）

- read_text 总数：`tests/**/test_*.py` 文件内正则 `read_text` 计数（2026-12-02 = 464）。
- 行号锚普查：正则 `(?:splitlines|split\([^)]*\))\s*\[\s*\d+\s*\]` 全树命中 40 处 / 20 文件，
  逐条人工复核为运行期数据解析（误报），故对被测源码的行号锚 = 0。
- p2_11 抽样：`ast.parse` 形态在 L39 / L2203 / L8621 等处已是常态。

## 5. 与 ROADMAP Wave 2 的衔接

- **W2-1b 已完成（2026-12-02）**：`tests/test_p2_11_round11.py`（9298 行 / 43 类 / 237 用例）已按主题拆为
  `tests/gates/` 7 文件（core 9 类收编全部共享符号 + 批次 01_11 / 12_19 / 20_25 / 26_29 / 32_34 / 35_37，
  最大 1842 行）；两处路径深度修正（REPO parents[2]→parents[3]、tools parent→parents[1]）随拆分落地。
  实测：拆分前后用例数与失败清单逐条一致（6 失败为 Batch34/35/36 既有债）；收集总数 7963 不变；
  本文件棘轮基线 464 零变化；ruff tests/gates 8 errors 与原文件同源零新增（CI ruff 只扫 app/，tests/
  不在阻断范围）。
- **W2-1c（拆 `scheduler.py` 1057 行 / `predict.py` 1252 行）**：动文件前先跑
  `test_no_line_number_anchors_on_tested_source`（应为绿）；子串锚升级 AST 后再动结构，
  每步全量回归 + 同步锚点 + CHANGELOG ROUND 条目。
