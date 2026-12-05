"""P2-11 历史候选 handler 的 AST 定位辅助。

历史 ``CANDIDATES`` 中的行号只作为稳定标识保留，绝不直接当作当前行号断言。
定位顺序：

1. 调用方提供语义锚点时，在所属函数（或模块级作用域）内匹配 handler 源码；
2. 函数内只有一个 handler 时直接定位；
3. 同组历史候选数与当前 handler 数一致时，按历史行号顺序与当前源码顺序配对。

这样新增无关 handler 会使第 3 步失效并要求重新核对裁定，而不是静默选错。
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from pathlib import Path


def _nearest_function(tree: ast.AST, target: ast.AST) -> str | None:
    parent: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[child] = node

    current = target
    while current in parent:
        current = parent[current]
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return current.name
    return None


def locate_except_handler(
    path: Path,
    legacy_line: int,
    function_name: str | None,
    *,
    peer_lines: Iterable[int],
    anchors: str | tuple[str, ...] = (),
) -> ast.ExceptHandler:
    """按所属函数与语义/顺序锚点返回历史候选对应的当前 handler。"""
    source = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(source, filename=str(path))
    scoped = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ExceptHandler)
        and _nearest_function(tree, node) == function_name
    ]
    if not scoped:
        scope = function_name or "<module>"
        raise AssertionError(f"{path}:{scope} 内没有 except handler；函数可能已被删除/拆分")

    if isinstance(anchors, str):
        anchors = (anchors,)
    if anchors:
        matched = []
        for handler in scoped:
            segment = ast.get_source_segment(source, handler) or ""
            if all(anchor in segment for anchor in anchors):
                matched.append(handler)
        # 外层 handler 的源码片段包含嵌套 handler；同一锚点可能同时命中外层
        # 与内层。此时选最内层（不再包含其它匹配 handler 的节点），而不是按
        # 行号猜测。互不嵌套的多处命中仍视为锚点不唯一并拒绝定位。
        innermost = [
            handler
            for handler in matched
            if not any(
                other is not handler
                and handler.lineno <= other.lineno
                and (other.end_lineno or other.lineno)
                <= (handler.end_lineno or handler.lineno)
                for other in matched
            )
        ]
        if len(innermost) != 1:
            raise AssertionError(
                f"{path}::{function_name} 的 handler 语义锚点 {anchors!r} "
                f"命中 {len(matched)} 处，其中最内层 {len(innermost)} 处（期望 1）"
            )
        return innermost[0]

    if len(scoped) == 1:
        return scoped[0]

    ordered_lines = sorted(peer_lines)
    ordered_handlers = sorted(scoped, key=lambda node: node.lineno)
    if len(ordered_lines) == len(ordered_handlers) and legacy_line in ordered_lines:
        index = ordered_lines.index(legacy_line)
        return ordered_handlers[index]

    raise AssertionError(
        f"{path}::{function_name} 有 {len(scoped)} 个 handler，"
        f"但历史候选组只有 {len(ordered_lines)} 个且未提供语义锚点；"
        "拒绝靠当前行号猜测，请核对裁定后补充 handler 锚点"
    )
