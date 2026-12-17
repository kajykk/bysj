"""平台管理员账号不变量（SSOT）。

R07：把"必须保留至少一个可用平台管理员"从账号生命周期服务内部提升为
跨服务共享不变量。此前只有 ``AdminAccountService`` 的停用/降级路径校验它，
``AnonymizeMixin.anonymize_user``（用户自删与管理员越权删除共用）直接匿名化，
平台只剩一个 active 管理员时自删会成功，平台再无可用管理员。

并发保护：判定必须在**写锁内**完成。PostgreSQL 对平台管理员集合
``SELECT ... FOR UPDATE``；SQLite 没有行锁，用 ``UPDATE users SET id = id``
拿数据库写锁（其写事务天然串行）。两个管理员同时自删时，后拿到锁的事务
重新计数会看到 1，从而以 409 拒绝——不会两个都成功。
"""

from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.contracts import (
    DEFAULT_TENANT_ID,
    USER_ROLE_ADMIN,
    USER_ROLE_SUPER_ADMIN,
    USER_STATUS_ACTIVE,
)
from app.core.exceptions import ServiceError
from app.models.user import User

# 平台管理员角色集合：账号管理与 GDPR 删除共用同一份定义
ADMIN_ROLES: frozenset[str] = frozenset({USER_ROLE_ADMIN, USER_ROLE_SUPER_ADMIN})

ACCOUNT_LAST_ADMIN_CODE = "ACCOUNT_LAST_ADMIN"
ACCOUNT_LAST_ADMIN_MESSAGE = "必须保留至少一个可用平台管理员"


def last_active_admin_error() -> ServiceError:
    """构造统一的 409 错误（错误码/文案/租户口径与账号服务保持一致）。"""
    return ServiceError(
        ACCOUNT_LAST_ADMIN_MESSAGE,
        code=ACCOUNT_LAST_ADMIN_CODE,
        status_code=409,
        tenant_id=DEFAULT_TENANT_ID,
    )


async def lock_platform_admin_rows(db: AsyncSession) -> None:
    """在判定前串行化平台管理员集合（方言分支）。

    必须在统计之前执行，且调用方不得在该语句之前开启"读后写"的事务窗口：
    SQLite 的 no-op UPDATE 同时承担"取得写锁"的作用。
    """
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "postgresql":
        await db.execute(
            select(User.id)
            .where(
                User.tenant_id == DEFAULT_TENANT_ID,
                User.role.in_(ADMIN_ROLES),
            )
            .order_by(User.id)
            .with_for_update()
        )
        return
    # SQLite 等无行锁方言：写事务串行化。原生 SQL 避免触发 ORM updated_at。
    await db.execute(
        text(
            "UPDATE users SET id = id "
            "WHERE tenant_id = :tenant_id AND role IN ('admin', 'super_admin')"
        ),
        {"tenant_id": DEFAULT_TENANT_ID},
    )


async def list_active_platform_admin_ids(db: AsyncSession) -> list[int]:
    """返回平台默认租户内 status=active 的管理员 ID（锁内调用）。"""
    stmt = select(User.id).where(
        User.tenant_id == DEFAULT_TENANT_ID,
        User.role.in_(ADMIN_ROLES),
        User.status == USER_STATUS_ACTIVE,
    )
    return list((await db.execute(stmt)).scalars().all())


async def ensure_not_last_active_admin(db: AsyncSession, target: User) -> None:
    """确认移除 ``target`` 后平台仍至少保留一个 active 管理员。

    Args:
        db: 当前事务 Session（函数内部自行加锁并重新计数）
        target: 即将被停用/降级/匿名化的账号（只需要 ``id``）

    Raises:
        ServiceError: 409 ``ACCOUNT_LAST_ADMIN`` —— target 是 active 管理员且
            锁内计数 ≤ 1（含并发导致集合归零的情形）。
    """
    await lock_platform_admin_rows(db)
    admin_ids = await list_active_platform_admin_ids(db)
    if target.id in admin_ids and len(admin_ids) <= 1:
        raise last_active_admin_error()
