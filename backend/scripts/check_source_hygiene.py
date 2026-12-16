#!/usr/bin/env python3
"""L2 源码卫生门禁：版本 SSOT 一致性与源码乱码检查。

校验：
1. 后端 config.py 的 app_version、pyproject.toml 的 project.version、
   frontend/package.json 的 version 三者一致；
2. RELEASE_VERSION 仍为 RELEASE_CODENAME 的别名，代号格式为 vX.Y...；
3. docs/architecture.md 头部引用 config.py 作为版本权威源（不硬编码版本号）；
4. backend/app、frontend/src 及关键配置文件中不含 U+FFFD 替换字符。

退出码：0 通过，1 失败。
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
CONFIG_FILE = BACKEND_DIR / "app" / "core" / "config.py"
PYPROJECT_FILE = BACKEND_DIR / "pyproject.toml"
FRONTEND_PACKAGE = REPO_ROOT / "frontend" / "package.json"
ARCH_DOC = REPO_ROOT / "docs" / "architecture.md"

_REPLACEMENT_CHAR = "\ufffd"
_ENCODING_SCAN_DIRS = (
    (BACKEND_DIR / "app", {".py"}),
    (
        REPO_ROOT / "frontend" / "src",
        {".ts", ".tsx", ".vue", ".js", ".mjs", ".json", ".scss", ".css"},
    ),
)
_ENCODING_SINGLE_FILES = (
    REPO_ROOT / "frontend" / "index.html",
    REPO_ROOT / "frontend" / "nginx.conf",
    ARCH_DOC,
)


def _read_config_versions(config_text: str) -> tuple[str, str]:
    app_version_match = re.search(r'^\s*app_version:\s*str\s*=\s*"([^"]+)"', config_text, re.MULTILINE)
    codename_match = re.search(r'^RELEASE_CODENAME\s*=\s*"([^"]+)"', config_text, re.MULTILINE)
    if not app_version_match or not codename_match:
        raise ValueError("无法从 config.py 解析 app_version / RELEASE_CODENAME")
    return app_version_match.group(1), codename_match.group(1)


def check_versions() -> tuple[list[str], str]:
    """返回 (错误列表, 版本摘要)。"""
    errors: list[str] = []
    try:
        config_text = CONFIG_FILE.read_text(encoding="utf-8")
        app_version, codename = _read_config_versions(config_text)
        pyproject = tomllib.loads(PYPROJECT_FILE.read_text(encoding="utf-8"))
        package = json.loads(FRONTEND_PACKAGE.read_text(encoding="utf-8"))
    except Exception as exc:  # 门禁脚本需集中汇报解析失败
        return [f"版本信息解析失败: {exc}"], "unknown"

    pyproject_version = str(pyproject.get("project", {}).get("version", ""))
    frontend_version = str(package.get("version", ""))

    if pyproject_version != app_version:
        errors.append(
            f"backend/pyproject.toml version={pyproject_version!r} 与 config.app_version={app_version!r} 不一致"
        )
    if frontend_version != app_version:
        errors.append(
            f"frontend/package.json version={frontend_version!r} 与 config.app_version={app_version!r} 不一致"
        )
    if "RELEASE_VERSION = RELEASE_CODENAME" not in config_text:
        errors.append("config.py 缺少 RELEASE_VERSION = RELEASE_CODENAME 兼容别名声明")
    if not re.match(r"^v\d+\.\d+", codename):
        errors.append(f"RELEASE_CODENAME={codename!r} 不符合 vX.Y... 命名约定")

    if not ARCH_DOC.exists():
        errors.append("docs/architecture.md 不存在")
    else:
        head = "\n".join(ARCH_DOC.read_text(encoding="utf-8").splitlines()[:10])
        if "backend/app/core/config.py" not in head:
            errors.append("docs/architecture.md 头部必须引用 backend/app/core/config.py 作为版本 SSOT")

    summary = f"app_version={app_version}, release={codename}"
    return errors, summary


def _scan_file(path: Path) -> list[str]:
    rel = path.relative_to(REPO_ROOT).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return [f"{rel}: UTF-8 解码失败: {exc}"]
    return [
        f"{rel}:{lineno}: 含 U+FFFD 替换字符"
        for lineno, line in enumerate(text.splitlines(), 1)
        if _REPLACEMENT_CHAR in line
    ]


def check_encoding() -> list[str]:
    errors: list[str] = []
    seen: set[Path] = set()
    for root, suffixes in _ENCODING_SCAN_DIRS:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix not in suffixes:
                continue
            if "__pycache__" in path.parts or "node_modules" in path.parts:
                continue
            if path in seen:
                continue
            seen.add(path)
            errors.extend(_scan_file(path))
    for path in _ENCODING_SINGLE_FILES:
        if path.exists() and path not in seen:
            seen.add(path)
            errors.extend(_scan_file(path))
    return errors


def main() -> int:
    version_errors, summary = check_versions()
    encoding_errors = check_encoding()
    errors = version_errors + encoding_errors
    if errors:
        print("[source-hygiene] FAILED", file=sys.stderr)
        for item in errors[:50]:
            print(f"  - {item}", file=sys.stderr)
        if len(errors) > 50:
            print(f"  ... 其余 {len(errors) - 50} 项省略", file=sys.stderr)
        return 1
    print(f"[source-hygiene] OK ({summary}; no U+FFFD)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
