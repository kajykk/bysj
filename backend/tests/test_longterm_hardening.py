"""L1-L4 长期治理项回归测试。

覆盖：
- L1：import-linter 分层契约声明 + AST 层间依赖静态扫描
- L2：版本 SSOT / 文档引用 / 替换字符门禁脚本
- L3：前端预压缩与 nginx 缓存头/包体预算配置
- L4：# type: ignore / # noqa 棘轮门禁
"""

from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
APP_DIR = BACKEND_DIR / "app"
SCRIPTS_DIR = BACKEND_DIR / "scripts"


def _imports_under(package_dir: Path) -> list[tuple[str, str]]:
    imports: list[tuple[str, str]] = []
    for path in sorted(package_dir.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                modules = [node.module]
            for module in modules:
                imports.append((path.relative_to(APP_DIR).as_posix(), module))
    return imports


def _load_script(filename: str):
    path = SCRIPTS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestL1ImportBoundaries:
    """L1：新增分层契约与代码实际依赖保持一致。"""

    def test_importlinter_contracts_declared(self) -> None:
        content = (BACKEND_DIR / "pyproject.toml").read_text(encoding="utf-8")
        for contract_name in (
            "Services layer must not depend on api or ml layers",
            "ML layer must not depend on upper layers",
            "Models layer must not depend on upper layers",
        ):
            assert contract_name in content, f"缺少 import-linter 契约: {contract_name}"
        assert 'source_modules = ["app.services"]' in content
        assert 'source_modules = ["app.ml"]' in content
        assert 'source_modules = ["app.models"]' in content

    @pytest.mark.parametrize(
        ("source_pkg", "forbidden"),
        [
            ("services", ("app.api", "app.ml")),
            (
                "ml",
                (
                    "app.api",
                    "app.services",
                    "app.tasks",
                    "app.monitoring",
                    "app.models",
                ),
            ),
            (
                "models",
                (
                    "app.api",
                    "app.services",
                    "app.ml",
                    "app.tasks",
                    "app.monitoring",
                ),
            ),
        ],
    )
    def test_layers_have_no_forbidden_imports(self, source_pkg: str, forbidden: tuple[str, ...]) -> None:
        violations = [
            f"{rel} -> {module}"
            for rel, module in _imports_under(APP_DIR / source_pkg)
            if any(module == pkg or module.startswith(f"{pkg}.") for pkg in forbidden)
        ]
        assert not violations, f"app.{source_pkg} 存在被禁止的跨层依赖: " + ", ".join(violations)


class TestL2VersionAndEncoding:
    """L2：版本号唯一权威源与源码编码卫生。"""

    def test_source_hygiene_script_passes(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "check_source_hygiene.py")],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "no U+FFFD" in result.stdout

    def test_architecture_header_references_config_ssot(self) -> None:
        head = "\n".join((PROJECT_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8").splitlines()[:10])
        assert "backend/app/core/config.py" in head
        assert "v1.39" not in head

    def test_frontend_ui_version_uses_injected_ssot(self) -> None:
        auth_panel = (PROJECT_ROOT / "frontend" / "src" / "components" / "common" / "AuthBrandPanel.vue").read_text(
            encoding="utf-8"
        )
        sidebar = (
            PROJECT_ROOT / "frontend" / "src" / "layouts" / "components" / "main-layout" / "SidebarMenu.vue"
        ).read_text(encoding="utf-8")
        assert "appVersion = __APP_VERSION__" in auth_panel
        assert "appVersion = __APP_VERSION__" in sidebar
        assert ">v3.2<" not in auth_panel
        assert "v3.2.0" not in sidebar


class TestL3FrontendDelivery:
    """L3：预压缩/缓存头/包体预算与部署配置对齐。"""

    def test_vite_generates_gzip_not_brotli(self) -> None:
        content = (PROJECT_ROOT / "frontend" / "vite.config.ts").read_text(encoding="utf-8")
        assert "algorithms: ['gzip']" in content
        assert "algorithms: ['brotliCompress']" not in content

    def test_nginx_serves_gzip_static_and_no_cache_entry(self) -> None:
        content = (PROJECT_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
        assert "gzip_static on;" in content
        assert "location = /index.html" in content
        assert "location = /sw.js" in content
        assert content.count("expires -1;") >= 2

    def test_bundle_budget_script_wired(self) -> None:
        package = json.loads((PROJECT_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
        assert package["scripts"]["budget"] == "node scripts/check-bundle-budget.mjs"
        assert (PROJECT_ROOT / "frontend" / "scripts" / "check-bundle-budget.mjs").exists()


class TestL4QualityRatchet:
    """L4：类型/ lint 抑制标记棘轮。"""

    def test_ratchet_script_passes(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "check_quality_ratchet.py")],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "[quality-ratchet]" in result.stdout

    def test_count_suppressions_detects_markers(self, tmp_path: Path) -> None:
        module = _load_script("check_quality_ratchet.py")
        sample = tmp_path / "sample.py"
        sample.write_text("# type: ignore[arg-type]\n# noqa: E501\n", encoding="utf-8")
        counts = module.count_suppressions(tmp_path)
        assert counts["type_ignore"] == {"sample.py": 1}
        assert counts["noqa"] == {"sample.py": 1}
