"""变异见证：contract /auth/profile 鉴权断言必须依赖「摘除 override」。

变异 M1：把 without_user_override 的 pop 改为 get（不再摘除 get_current_user）。
判据：两节点必须从 GREEN 翻为 RED（404 != 401）；恢复后必须 GREEN。
"""
from __future__ import annotations

import os
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[3]
TEST = ROOT / "backend/tests/contract/test_auth_api.py"
PYEXE = ROOT / "backend/.venv/Scripts/python.exe"
NODES = [
    "tests/contract/test_auth_api.py::TestUserContract::test_get_user_info_unauthorized",
    "tests/contract/test_auth_api.py::TestUserContract::test_get_user_info_with_token",
]


def run(tag: str) -> int:
    env = {**os.environ,
           "TEST_DATABASE_URL": f"sqlite+aiosqlite:///./test_mutate_{tag}.db",
           "DATABASE_URL": f"sqlite+aiosqlite:///./test_mutate_{tag}.db"}
    r = subprocess.run(
        [str(PYEXE), "-m", "pytest", "-o",
         "addopts=--strict-markers --import-mode=importlib", "-p", "no:schemathesis",
         "--no-cov", "-q", "--tb=no", *NODES],
        cwd=ROOT / "backend", capture_output=True, text=True, env=env)
    tail = " | ".join((r.stdout + r.stderr).strip().splitlines()[-2:])
    print(f"[{tag}] rc={r.returncode} :: {tail}", flush=True)
    return r.returncode


snap = TEST.read_bytes()
try:
    original = snap.decode("utf-8")
    needle = "app.dependency_overrides.pop(get_current_user, None)"
    mutated = original.replace(needle, "app.dependency_overrides.get(get_current_user)", 1)
    if mutated == original:
        raise SystemExit("MUTATION_TARGET_NOT_FOUND: pop(get_current_user) 未匹配")
    print("=== BASELINE (修复态) ===", flush=True)
    base = run("green")
    print("=== M1 (override 未摘除) ===", flush=True)
    TEST.write_bytes(mutated.encode("utf-8"))
    red = run("red")
    print("=== RESTORED (修复态) ===", flush=True)
    TEST.write_bytes(snap)
    restored = run("restore")
finally:
    TEST.write_bytes(snap)

print("BYTE_IDENTICAL =", TEST.read_bytes() == snap)
print("VERDICT =", "PASS" if base == 0 and red != 0 and restored == 0 else "FAIL")
