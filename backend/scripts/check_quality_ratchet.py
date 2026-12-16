#!/usr/bin/env python3
"""L4 质量抑制棘轮：禁止新增 ``# type: ignore`` / ``# noqa``。

基线只许降不许升。需要新增豁免时，先修复根因；确需提高基线必须在评审中说明。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1] / "app"

# 2026-12-16 基线（与脚本首次落地时的 app/ 实测一致）
TYPE_IGNORE_BASELINE = 11
NOQA_BASELINE = 71

_PATTERNS = {
    "type_ignore": re.compile(r"#\s*type:\s*ignore"),
    "noqa": re.compile(r"#\s*noqa"),
}
_BASELINES = {
    "type_ignore": TYPE_IGNORE_BASELINE,
    "noqa": NOQA_BASELINE,
}


def count_suppressions(app_dir: Path = APP_DIR) -> dict[str, dict[str, int]]:
    """返回 {类型: {相对路径: 出现次数}}。"""
    result: dict[str, dict[str, int]] = {key: {} for key in _PATTERNS}
    for path in sorted(app_dir.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(app_dir).as_posix()
        for key, pattern in _PATTERNS.items():
            count = len(pattern.findall(text))
            if count:
                result[key][rel] = count
    return result


def main() -> int:
    counts = count_suppressions()
    totals = {key: sum(files.values()) for key, files in counts.items()}
    print(
        "[quality-ratchet] "
        f"type: ignore {totals['type_ignore']}/{TYPE_IGNORE_BASELINE}, "
        f"noqa {totals['noqa']}/{NOQA_BASELINE}"
    )

    violations = [key for key in _PATTERNS if totals[key] > _BASELINES[key]]
    if not violations:
        return 0

    print(
        "[quality-ratchet] FAILED: 检测到新增抑制标记（只许降不许升）",
        file=sys.stderr,
    )
    for key in violations:
        top_files = sorted(counts[key].items(), key=lambda item: (-item[1], item[0]))[:5]
        detail = ", ".join(f"{rel}={count}" for rel, count in top_files)
        print(
            f"  - {key}: {totals[key]} > {_BASELINES[key]} (top: {detail})",
            file=sys.stderr,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
