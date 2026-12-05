"""变异见证：health startup 用例必须自带 app.state.started 隔离。

先注入与 CI 同型的残留（会话级 lifespan 之后把模块级 started 置 False 且不恢复），
再跑生产 health 用例节点：

  BASELINE（修复态，用例内 monkeypatch 钉住 started=True） -> GREEN
  M1（去掉该隔离行）                                       -> RED
  RESTORED（修复态）                                       -> GREEN

判据：只有隔离行是必要因时 VERDICT 才为 PASS。脚本自行还原所有被改文件。
"""
from __future__ import annotations

import os
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[3]
HEALTH = ROOT / "backend/tests/api/test_health_and_admin_logs.py"
RESIDUAL = ROOT / "backend/tests/api/test_aaa_started_residual.py"
PYEXE = ROOT / "backend/.venv/Scripts/python.exe"

RESIDUAL_SRC = '''"""注入与 CI 同型的模块级 started 残留（lifespan 已启动之后）。"""
from app.main import app


def test_inject_residual(client):
    assert app.state.started is True
    app.state.started = False
'''

NODES = [
    "tests/api/test_aaa_started_residual.py::test_inject_residual",
    "tests/api/test_health_and_admin_logs.py::test_health_startup_returns_started_flag",
]


def run(tag: str) -> int:
    env = {**os.environ,
           "TEST_DATABASE_URL": f"sqlite+aiosqlite:///./test_mutate_started_{tag}.db",
           "DATABASE_URL": f"sqlite+aiosqlite:///./test_mutate_started_{tag}.db"}
    r = subprocess.run(
        [str(PYEXE), "-m", "pytest", "-o",
         "addopts=--strict-markers --import-mode=importlib", "-p", "no:schemathesis",
         "--no-cov", "-q", "--tb=line", *NODES],
        cwd=ROOT / "backend", capture_output=True, text=True, env=env)
    tail = " | ".join((r.stdout + r.stderr).strip().splitlines()[-2:])
    print(f"[{tag}] rc={r.returncode} :: {tail}", flush=True)
    return r.returncode


health_snap = HEALTH.read_bytes()
needle = '    monkeypatch.setattr(app.state, "started", True, raising=False)'
try:
    source = health_snap.decode("utf-8")
    mutant = source.replace(needle, "    pass  # MUTANT: 无 started 隔离", 1)
    if mutant == source:
        raise SystemExit("MUTATION_TARGET_NOT_FOUND: health 隔离行未匹配")

    RESIDUAL.write_text(RESIDUAL_SRC, encoding="utf-8")
    print("=== BASELINE (修复态 + 残留注入) ===", flush=True)
    base = run("green")
    HEALTH.write_bytes(mutant.encode("utf-8"))
    print("=== M1 (去掉 health 隔离 + 残留注入) ===", flush=True)
    red = run("red")
    HEALTH.write_bytes(health_snap)
    print("=== RESTORED (修复态 + 残留注入) ===", flush=True)
    restored = run("restore")
finally:
    HEALTH.write_bytes(health_snap)
    RESIDUAL.unlink(missing_ok=True)

print("HEALTH_BYTE_IDENTICAL =", HEALTH.read_bytes() == health_snap)
print("RESIDUAL_REMOVED =", not RESIDUAL.exists())
print("VERDICT =", "PASS" if base == 0 and red != 0 and restored == 0 else "FAIL")
