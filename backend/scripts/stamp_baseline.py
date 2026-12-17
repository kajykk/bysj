"""旧库「基线对齐」脚本 (R10).

背景
----
R10 之前迁移链以 ``eab25055097a`` 起算且首条 ``upgrade()`` 为空实现，空库
``alembic upgrade head`` 并不建表；实际部署靠
``Base.metadata.create_all() + alembic stamp head`` 兜底。R10 已用一次性静态
基线 ``0001_baseline_schema`` 取代旧链，旧 22 条迁移归档到
``backend/alembic/legacy_versions/``（不参与 version_locations）。

因此旧库（``alembic_version.version_num = s3b4c5d6e7f8``）在 stamp 之前执行
任何 alembic 命令都会报 ``Can't locate revision identified by ...``。本脚本
负责这一步映射，并且**只改版本号、不执行 DDL、不动业务数据**。

判定规则（只读）
----------------
1. 读取 ``alembic_version``：必须是旧 head / 为空 / 已是新基线；
   其它值一律拒绝（说明库来路不明，需人工确认）。
2. 用 ``0001_baseline_schema.py`` 的 AST 快照（表、列、可空性、索引名）
   与目标库实际结构逐项比对 —— **不 import app.models**，避免模型演进
   导致「基线期望」随时间漂移。
3. 缺表 / 缺列 / 可空性不一致 → 拒绝 stamp（退出码 2）并输出差异。
   多余表、多余列、缺失索引 → 仅告警（历史库常见存量漂移，不阻断）。

用法
----
    python scripts/stamp_baseline.py --dry-run   # 只读比对，打印将要做什么
    python scripts/stamp_baseline.py             # 比对通过后执行 alembic stamp

执行正式 stamp 前请先备份：``pg_dump -Fc "$DATABASE_URL" > before_stamp.dump``。
回滚见 ``docs/DEPLOYMENT_GUIDE.md`` 的「数据库迁移」章节。
"""
from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import sqlalchemy as sa

BACKEND_ROOT = Path(__file__).resolve().parent.parent

# 直接以 ``python scripts/stamp_baseline.py`` 运行时 sys.path[0] 是 scripts/，
# 必须显式补 backend/ 才能 import app.core.config（与 init_db.py 同口径）。
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

BASELINE_REVISION = "0001_baseline_schema"
BASELINE_FILE = BACKEND_ROOT / "alembic" / "versions" / f"{BASELINE_REVISION}.py"

#: 旧链末端 revision -> 归档目录。旧库只允许从这些值映射到新基线。
LEGACY_HEADS: tuple[str, ...] = ("s3b4c5d6e7f8",)

#: Alembic 自身维护的表，不参与「表集合」比对。
IGNORED_TABLES: frozenset[str] = frozenset({"alembic_version"})

EXIT_OK = 0
EXIT_UNEXPECTED = 1
EXIT_SCHEMA_MISMATCH = 2
EXIT_UNKNOWN_VERSION = 3


@dataclass(frozen=True)
class TableSpec:
    """一张表的期望结构：列名 -> 是否可空；索引名集合。"""

    name: str
    columns: dict[str, bool] = field(default_factory=dict)
    indexes: frozenset[str] = frozenset()


@dataclass
class SchemaDiff:
    """基线快照与目标库的差异集合。"""

    missing_tables: list[str] = field(default_factory=list)
    extra_tables: list[str] = field(default_factory=list)
    missing_columns: dict[str, list[str]] = field(default_factory=dict)
    extra_columns: dict[str, list[str]] = field(default_factory=dict)
    nullable_mismatches: list[tuple[str, str, bool, bool]] = field(default_factory=list)
    missing_indexes: dict[str, list[str]] = field(default_factory=dict)

    @property
    def blocking(self) -> bool:
        """会破坏「旧库 == 基线」语义、必须拒绝 stamp 的差异。"""
        return bool(
            self.missing_tables
            or self.missing_columns
            or self.nullable_mismatches
        )

    @property
    def has_warnings(self) -> bool:
        return bool(self.extra_tables or self.extra_columns or self.missing_indexes)


def parse_baseline(path: Path = BASELINE_FILE) -> dict[str, TableSpec]:
    """静态解析基线迁移，抽取表 / 列 / 可空性 / 索引名.

    只读 AST，不执行迁移、不 import app.*：基线是一次性快照，解析结果就是
    「库应该长什么样」的唯一权威。

    Raises:
        FileNotFoundError: 基线文件不存在。
        SyntaxError: 基线文件无法解析。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    tables: dict[str, TableSpec] = {}
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    ]

    # 两遍扫描：先建表，再挂索引（不依赖自动生成代码的语句顺序）。
    for node in calls:
        if node.func.attr != "create_table":
            continue
        name = _str_arg(node, 0)
        if name is None:
            continue
        columns: dict[str, bool] = {}
        for arg in node.args[1:]:
            if not (
                isinstance(arg, ast.Call)
                and isinstance(arg.func, ast.Attribute)
                and arg.func.attr == "Column"
            ):
                continue
            col_name = _str_arg(arg, 0)
            if col_name is None:
                continue
            columns[col_name] = _column_nullable(arg)
        tables[name] = TableSpec(name=name, columns=columns)

    for node in calls:
        if node.func.attr != "create_index":
            continue
        index_name = _str_arg(node, 0)
        table_name = _str_arg(node, 1)
        if not index_name or not table_name or table_name not in tables:
            continue
        current = tables[table_name]
        tables[table_name] = TableSpec(
            name=current.name,
            columns=current.columns,
            indexes=current.indexes | {index_name},
        )

    return tables


def _str_arg(call: ast.Call, position: int) -> str | None:
    if len(call.args) <= position:
        return None
    arg = call.args[position]
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value
    return None


def _column_nullable(call: ast.Call) -> bool:
    """``sa.Column(..., nullable=False)`` -> False；未声明按 SQLAlchemy 默认 True。"""
    for kw in call.keywords:
        if kw.arg == "nullable":
            return not (isinstance(kw.value, ast.Constant) and kw.value.value is False)
    return True


def sync_database_url(url: str) -> str:
    """把异步驱动 URL 转成同步驱动（与 alembic/env.py 同口径）。"""
    if "+asyncpg" in url:
        return url.replace("+asyncpg", "+psycopg2")
    if "+aiosqlite" in url:
        return url.replace("+aiosqlite", "")
    return url


def inspect_schema(conn: sa.Connection) -> dict[str, TableSpec]:
    """读取目标库实际结构（表 / 列 / 可空性 / 索引名）.

    SQLite 分支直接读 ``sqlite_master``：SQLAlchemy 2.0 的反射会跳过表达式索引
    （``uq_canary_records_single_running``），改用目录表可避免误报「索引缺失」。
    """
    inspector = sa.inspect(conn)
    dialect = conn.dialect.name
    actual: dict[str, TableSpec] = {}
    for table_name in inspector.get_table_names():
        if table_name in IGNORED_TABLES:
            continue
        columns = {
            str(col["name"]): bool(col.get("nullable", True))
            for col in inspector.get_columns(table_name)
        }
        if dialect == "sqlite":
            rows = conn.execute(
                sa.text(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'index' AND tbl_name = :table"
                ),
                {"table": table_name},
            ).fetchall()
            indexes = frozenset(str(row[0]) for row in rows if row[0])
        else:
            indexes = frozenset(
                str(idx["name"])
                for idx in inspector.get_indexes(table_name)
                if idx.get("name")
            )
        actual[table_name] = TableSpec(
            name=table_name, columns=columns, indexes=indexes
        )
    return actual


def diff_schemas(
    expected: dict[str, TableSpec], actual: dict[str, TableSpec]
) -> SchemaDiff:
    """比对期望（基线）与实际（目标库），区分阻断项与告警项。"""
    diff = SchemaDiff()
    for name, spec in expected.items():
        if name not in actual:
            diff.missing_tables.append(name)
            continue
        actual_columns = actual[name].columns
        missing = [c for c in spec.columns if c not in actual_columns]
        if missing:
            diff.missing_columns[name] = missing
        extra = [c for c in actual_columns if c not in spec.columns]
        if extra:
            diff.extra_columns[name] = extra
        for col_name, expected_nullable in spec.columns.items():
            if col_name not in actual_columns:
                continue
            actual_nullable = actual_columns[col_name]
            # 基线 NOT NULL 而库可空 = 约束缺失（阻断）；反向只是更严格（告警）。
            if expected_nullable is False and actual_nullable is True:
                diff.nullable_mismatches.append(
                    (name, col_name, expected_nullable, actual_nullable)
                )
        missing_idx = sorted(spec.indexes - actual[name].indexes)
        if missing_idx:
            diff.missing_indexes[name] = missing_idx

    diff.extra_tables = sorted(set(actual) - set(expected))
    return diff


def print_diff(diff: SchemaDiff) -> None:
    """打印差异报告（阻断项 -> stderr，告警项 -> stdout）。"""
    if diff.missing_tables:
        print(f"[DIFF] 缺少 {len(diff.missing_tables)} 张基线表:", file=sys.stderr)
        for name in diff.missing_tables:
            print(f"  - {name}", file=sys.stderr)
    for table, columns in diff.missing_columns.items():
        print(f"[DIFF] 表 {table} 缺少列: {', '.join(columns)}", file=sys.stderr)
    for table, column, expected_nullable, actual_nullable in diff.nullable_mismatches:
        print(
            f"[DIFF] 表 {table}.{column} 可空性不一致: "
            f"基线 nullable={expected_nullable}, 库 nullable={actual_nullable}",
            file=sys.stderr,
        )
    if diff.extra_tables:
        print(f"[WARN] 库中存在基线之外的 {len(diff.extra_tables)} 张表（不阻断）:")
        for name in diff.extra_tables:
            print(f"  - {name}")
    for table, columns in diff.extra_columns.items():
        print(f"[WARN] 表 {table} 存在基线之外的列（不阻断）: {', '.join(columns)}")
    for table, indexes in diff.missing_indexes.items():
        print(
            f"[WARN] 表 {table} 缺少 {len(indexes)} 个基线索引（不阻断，"
            "请用 init_db.py 自检确认是否为已知存量漂移）: "
            + ", ".join(indexes)
        )


def read_alembic_versions(conn: sa.Connection) -> list[str] | None:
    """读取 alembic_version；表不存在时返回 None。"""
    inspector = sa.inspect(conn)
    if "alembic_version" not in inspector.get_table_names():
        return None
    rows = conn.execute(sa.text("SELECT version_num FROM alembic_version")).fetchall()
    return [str(row[0]) for row in rows if row[0] is not None]


def classify_version(versions: list[str] | None) -> tuple[str, str]:
    """判定库的版本状态.

    Returns:
        (状态, 说明)。状态取值：``baseline`` / ``legacy`` / ``unstamped`` /
        ``unknown``。
    """
    if versions is None:
        return "unstamped", "库中没有 alembic_version 表"
    if len(versions) > 1:
        return "unknown", f"alembic_version 存在多条记录（多 head）: {versions}"
    if not versions:
        return "unstamped", "alembic_version 为空（无版本记录）"
    version = versions[0]
    if version == BASELINE_REVISION:
        return "baseline", f"已是新基线 {BASELINE_REVISION}"
    if version in LEGACY_HEADS:
        return "legacy", f"旧 head {version}"
    return "unknown", f"未登记的 revision {version}"


def run_stamp() -> subprocess.CompletedProcess[str]:
    """执行 ``alembic stamp --purge 0001_baseline_schema``（仅改写版本号）.

    必须带 ``--purge``：旧 head 已不在 revision map 中，普通 ``alembic stamp``
    会先解析当前版本并直接报 ``Can't locate revision identified by
    's3b4c5d6e7f8'``（2026-12-18 实测）。``--purge`` 只清空 ``alembic_version``
    再写入目标值；调用前已校验该表最多一行且版本属于 LEGACY_HEADS，
    因此不会误删多 head 状态。
    """
    return subprocess.run(
        [sys.executable, "-m", "alembic", "stamp", "--purge", BASELINE_REVISION],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _resolve_database_url(explicit: str | None) -> str:
    if explicit:
        return explicit
    # 延迟导入：避免脚本被单测 exec 时拉起完整 Settings 校验。
    from app.core.config import settings  # noqa: PLC0415

    return settings.database_url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "旧库基线对齐：只读校验目标库结构是否与 0001_baseline_schema 一致，"
            "一致才执行 alembic stamp（不改数据）"
        )
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只读比对并输出将要执行的动作，不执行 stamp",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="目标库 URL（默认取 settings.database_url / DATABASE_URL）",
    )
    args = parser.parse_args(argv)

    database_url = sync_database_url(_resolve_database_url(args.database_url))
    print(f"[INFO] 目标库: {_mask(database_url)}")

    expected = parse_baseline()
    engine = sa.create_engine(database_url)
    try:
        with engine.connect() as conn:
            versions = read_alembic_versions(conn)
            state, reason = classify_version(versions)
            print(f"[INFO] 版本状态: {state}（{reason}）")
            if state == "unknown":
                print(
                    "[ERROR] 拒绝 stamp：库的版本状态无法映射到新基线。\n"
                    f"        LEGACY_HEADS={LEGACY_HEADS}，BASELINE={BASELINE_REVISION}。\n"
                    "        请人工确认该库来路，或在备份后走「新建库 + 数据迁移」流程。",
                    file=sys.stderr,
                )
                return EXIT_UNKNOWN_VERSION
            if state == "baseline":
                print("[OK] 已是新基线，无需重复 stamp")
                return EXIT_OK

            actual = inspect_schema(conn)
    finally:
        engine.dispose()

    diff = diff_schemas(expected, actual)
    print(
        f"[INFO] 基线快照: {len(expected)} 张表 / "
        f"{sum(len(spec.columns) for spec in expected.values())} 列"
    )
    print_diff(diff)

    if diff.blocking:
        print(
            "[ERROR] 拒绝 stamp：目标库结构与基线不一致（见上方 [DIFF]）。\n"
            "        stamp 只改版本号不会补结构；强行 stamp 会让后续迁移基于错误假设。\n"
            "        处理方式：备份后补跑缺失结构，或按部署文档从备份恢复/新建库。",
            file=sys.stderr,
        )
        return EXIT_SCHEMA_MISMATCH

    if not diff.has_warnings:
        print("[OK] 表集合 / 关键列 / 可空性 / 索引与基线完全一致")

    if args.dry_run:
        print(
            f"[DRY-RUN] 校验通过；正式执行将运行: alembic stamp --purge {BASELINE_REVISION}\n"
            "[DRY-RUN] 未修改任何数据库内容"
        )
        return EXIT_OK

    print("[WARN] 即将执行 stamp：请确认已完成备份（pg_dump -Fc）。")
    result = run_stamp()
    if result.returncode != 0:
        print(f"[ERROR] alembic stamp 失败: {result.stderr}", file=sys.stderr)
        return EXIT_UNEXPECTED
    print(f"[OK] alembic stamp {BASELINE_REVISION} 完成")
    if result.stdout.strip():
        print(result.stdout.strip())
    print(
        "[NEXT] 校验：alembic current（应为 "
        f"{BASELINE_REVISION} (head)）；随后 alembic upgrade head、alembic check"
    )
    return EXIT_OK


def _mask(url: str) -> str:
    """隐藏 URL 中的密码，仅用于日志。"""
    if "@" not in url or "://" not in url:
        return url
    scheme, rest = url.split("://", 1)
    if "@" not in rest:
        return url
    credentials, host = rest.split("@", 1)
    user = credentials.split(":", 1)[0]
    return f"{scheme}://{user}:***@{host}"


if __name__ == "__main__":
    raise SystemExit(main())
