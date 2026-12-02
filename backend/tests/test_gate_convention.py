"""W2-1a 闸门 AST 化约定守门（2026-12-02，ROADMAP Wave 2 第一步）。

背景：实测（2026-12-02 普查，CHANGELOG 同日条目）tests 树共 422 个 test_*.py，
68 个文件含 464 处 read_text 源码断言——闸门本意防行为回退，实际锁死了文件形态：
任何拆分/重构（W2-1b 拆 test_p2_11_round11.py、W2-1c 拆 scheduler.py/predict.py）
都会让子串锚误断，重构成本被闸门本身锁死。

约定（全文见 docs/GATES_CONVENTION.md）：
1. 新闸门一律 AST/语义级（ast.parse 后断言节点/导入/调用，先例：
   scripts/detect_circular_imports.py、test_p2_11_round11.py 的 Import/ExceptHandler 断言）；
2. 存量子串锚「触碰即改」：改到哪个被测文件，就把指向它的文本断言升级为 AST 级；
3. 行号锚点禁止新增（对被测源码 splitlines()[N] / split("\\n")[N] 取行断言，
   2026-12-02 普查全仓实测 0 处，历史锚点已在历轮 ROUND 中符号化）。

本文件锁定棘轮基线，只许降不许升：
- read_text 总数基线 464（2026-12-02）：新增源码文本断言必须走 AST 路线；
  删除性重构使总数下降时，同步下调 BASELINE_READ_TEXT 并记 CHANGELOG。
"""

import ast
import re
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SELF = Path(__file__).resolve()
BASELINE_READ_TEXT = 464  # 2026-12-02 普查（tests/**/test_*.py，不含本守门文件；降后同步改此处并记 CHANGELOG）

# 行号锚形态（保守）：对 read_text 结果变量做 splitlines()[N] 或 split("\n")[N] 数字索引。
# 运行期数据解析（CSV 的 split(",")[1]、CSP 头、pytest 输出等）不作用于 read_text 变量，不会误报。
_LINE_ANCHOR_TMPL = r"\b{var}\s*\.\s*(?:splitlines\s*\(\s*\)|split\s*\(\s*['\"]\\n['\"]\s*\))\s*\[\s*\d+\s*\]"


def _iter_gate_files():
    for p in sorted(TESTS_DIR.rglob("test_*.py")):
        if p.resolve() != SELF:  # 守门文件自身不计入棘轮
            yield p


def test_read_text_ratchet_only_decreases():
    """read_text 源码文本断言总数只许降（W2-1a 棘轮）。"""
    total = 0
    for p in _iter_gate_files():
        total += len(re.findall(r"read_text", p.read_text(encoding="utf-8", errors="ignore")))
    assert total <= BASELINE_READ_TEXT, (
        f"read_text 断言总数 {total} 超过棘轮基线 {BASELINE_READ_TEXT}。"
        "新闸门请用 AST/语义级断言（docs/GATES_CONVENTION.md 约定 1）；"
        "若为删除性重构使总数下降，请同步下调 BASELINE_READ_TEXT 并记 CHANGELOG。"
    )


def test_no_line_number_anchors_on_tested_source():
    """对被测源码的行号锚点必须为 0（W2-1a 约定 3）。

    实现：解析每个测试文件自身的 AST，收集「变量 = <...>.read_text(...)」赋值的目标名
    （含 AnnAssign），再对该变量匹配行号锚正则。已知保守缺口（记为设计取舍，不做机器补齐）：
    经函数参数/容器间接传递的 read_text 结果不会被追踪。
    """
    offenders = []
    for p in _iter_gate_files():
        src = p.read_text(encoding="utf-8", errors="ignore")
        try:
            tree = ast.parse(src, filename=str(p))
        except SyntaxError:
            continue
        read_text_vars = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                value = node.value
                if (
                    isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Attribute)
                    and value.func.attr == "read_text"
                ):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for t in targets:
                        if isinstance(t, ast.Name):
                            read_text_vars.add(t.id)
        for var in sorted(read_text_vars):
            if re.search(_LINE_ANCHOR_TMPL.format(var=re.escape(var)), src):
                offenders.append(f"{p.relative_to(TESTS_DIR)}: 变量 {var!r}")
    assert not offenders, (
        "发现对被测源码的行号锚点（W2-1a 约定 3 禁止新增，先符号化再改结构）：\n  "
        + "\n  ".join(offenders)
    )
