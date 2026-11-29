# backend/tools/archive — 历史轮次归档脚本（非测试，不被 pytest 收集）

2026-11-29 从 `backend/tests/`（主要是 `tests/tools/`）迁出的 47 个**零引用**脚本：`git grep -w <脚本名>`
在全部跟踪文件（README / CHANGELOG / docs / CI / 其他脚本与测试）中均无命中，且全仓无
glob / f-string 动态发现它们的代码。迁移用 `git mv`，历史可追溯。

- 主体是 ROUND_13 批次整改的变异见证脚本 `mutate_p2_35_round13_batch*.py`（每条批次的
  「变异 → 闸门变红 → 还原」一次性见证，结论已写进 CHANGELOG 对应条目，脚本本身不再被引用）。
- 其余为 probe / verify / pick 类一次性审计脚本，以及 `tests/scripts/d1_verify_contract.py`。

`tests/tools/` 下另有 3 个 `_tmp_*.py`：未跟踪且被 `.gitignore`（`_*.py`）忽略的本地临时脚本，不属本次范围。

仍留在 `tests/` 的 87 个非测试 .py 是**活工具或被引用的辅助模块**（被 README 复现命令、CHANGELOG、CI
或其他测试/脚本引用，如 `check_portfolio_numbers.py` / `leakage_audit_scan.py` / `portfolio_demo.py`；
以及 6 个必须留下的 `__init__.py`），迁移需同步改引用，另行处理。

目录刻意留在 `backend/` 下：`tests/stability/baseline_test.py` 对 `BACKEND_DIR.rglob("*.py")`
做全树扫描，移出 backend 会改变其计数基线。本目录不进镜像（Dockerfile 只 COPY app/ alembic/ scripts/，
且已加入 backend/.dockerignore）。