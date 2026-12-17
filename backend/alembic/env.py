from __future__ import annotations

import logging
from logging.config import fileConfig
from urllib.parse import urlparse, urlunparse

import sqlalchemy as sa
from sqlalchemy import engine_from_config, pool

from alembic import context
from app.core.config import settings
from app.models import Base

config = context.config
sync_db_url = settings.database_url
if "+asyncpg" in sync_db_url:
    sync_db_url = sync_db_url.replace("+asyncpg", "+psycopg2")
if "+aiosqlite" in sync_db_url:
    sync_db_url = sync_db_url.replace("+aiosqlite", "")
config.set_main_option("sqlalchemy.url", sync_db_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# ISS-049 修复：对数据库 URL 做脱敏处理，防止含凭据的 URL 被日志记录
# 仅用于日志显示，不影响实际连接（实际 URL 已通过 config.set_main_option 设置）
logger = logging.getLogger("alembic.env")


def _mask_db_url(url: str) -> str:
    """脱敏数据库 URL，将 password 部分替换为 ***，仅用于日志显示.

    示例:
        postgresql://user:secret@host:5432/db
        → postgresql://user:***@host:5432/db
    """
    try:
        parsed = urlparse(url)
        if parsed.password is None:
            return url
        # 重建 URL，将 password 替换为 ***
        masked_netloc = parsed.hostname or ""
        if parsed.port:
            masked_netloc = f"{masked_netloc}:{parsed.port}"
        if parsed.username:
            masked_netloc = f"{parsed.username}:***@{masked_netloc}"
        return urlunparse(parsed._replace(netloc=masked_netloc))
    except Exception:
        # 解析失败时返回占位符，避免泄露原始 URL
        return "<unparseable-db-url>"


logger.info("Alembic using database URL: %s", _mask_db_url(sync_db_url))

target_metadata = Base.metadata

# R10: target_metadata 仅供 ``revision --autogenerate`` 与 ``alembic check`` 比对使用。
# 迁移文件本身（尤其 0001_baseline_schema）**不得** import app.*：一旦迁移依赖 ORM
# 定义，模型演进就会让已发布基线的语义随时间漂移，空库重建结果不再可复现。


def render_item(type_: str, obj: object, autogen_context: object) -> str | bool:
    """把自定义 ``TypeDecorator`` 渲染为其底层实现类型.

    R10 背景：``EncryptedString`` 这类自定义类型会被 autogenerate 渲染成
    ``app.core.pii_crypto.EncryptedString(length=257)``，但**不会**生成对应
    import 语句，迁移执行时直接 ``NameError``（2026-12-18 实测）。统一降级为
    ``impl`` 类型（``String`` → ``VARCHAR``），与数据库实际列类型一致。

    返回 ``False`` 表示交回 Alembic 默认渲染。
    """
    if type_ == "type" and isinstance(obj, sa.types.TypeDecorator):
        return f"sa.{obj.impl!r}"
    return False


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_item=render_item,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_item=render_item,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
