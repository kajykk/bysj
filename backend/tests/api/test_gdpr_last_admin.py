"""R07：GDPR 删除纳入"最后管理员保护"回归测试。

覆盖：
1. 平台仅剩 1 个 active 管理员时自删 → 409 ACCOUNT_LAST_ADMIN，账号与 PII 不变、
   refresh session 不撤销、拒绝审计可查且不含敏感值
2. 存在 ≥2 个 active 管理员时删除其一成功，剩余管理员可正常登录，成功审计只写一次
3. 管理员端删除另一管理员走同一不变量
4. 普通用户/咨询师自删不受影响
5. SQLite 串行用例：前一个事务删除成功后，后一个事务锁内重新计数被拒
6. PostgreSQL 双会话并发用例（需要 BYSJ_POSTGRES_URL，未提供时跳过）
"""

from __future__ import annotations

import asyncio
import os
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.exceptions import ServiceError
from app.core.pii_crypto import compute_blind_index
from app.core.security import get_password_hash
from app.models import Base
from app.models.admin import OperationLog
from app.models.auth import RefreshTokenSession
from app.models.tenant import Tenant
from app.models.user import EmergencyContact, User, UserProfile

PASSWORD = "StrongPass123!"
_PASSWORD_HASH = get_password_hash(PASSWORD)


async def _create_user(
    db,
    username: str,
    *,
    role: str = "user",
    status: str = "active",
    tenant_id: int = 1,
    with_contact: bool = False,
) -> User:
    user = User(
        username=username,
        email=f"{username}@example.com",
        email_hash=compute_blind_index(f"{username}@example.com", "email"),
        phone="13800138000",
        password_hash=_PASSWORD_HASH,
        role=role,
        status=status,
        tenant_id=tenant_id,
    )
    db.add(user)
    await db.flush()
    db.add(UserProfile(user_id=user.id, nickname=username))
    if with_contact:
        db.add(
            EmergencyContact(
                user_id=user.id,
                name="紧急联系人甲",
                relationship="父母",
                phone="13900139000",
            )
        )
    await db.flush()
    return user


async def _add_session(db, user_id: int, jti: str) -> None:
    db.add(
        RefreshTokenSession(
            user_id=user_id,
            jti=jti,
            expires_at=datetime(2099, 1, 1),
        )
    )
    await db.flush()


async def _audit_rows(db, action: str, target_id: int) -> list[OperationLog]:
    return list(
        (
            await db.execute(
                select(OperationLog).where(
                    OperationLog.action_type == action,
                    OperationLog.target_id == target_id,
                )
            )
        )
        .scalars()
        .all()
    )


@pytest.mark.asyncio
async def test_last_active_admin_self_delete_is_rejected_without_side_effects(
    client: TestClient, db_session, as_role
):
    admin = await _create_user(
        db_session, "only_platform_admin", role="admin", with_contact=True
    )
    await _add_session(db_session, admin.id, "jti-last-admin")
    await db_session.commit()
    original_hash = admin.email_hash

    as_role("admin", admin.id)
    response = client.post(
        "/api/v1/user/gdpr/delete",
        json={"password": PASSWORD, "confirm": True},
    )

    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "ACCOUNT_LAST_ADMIN"
    assert "必须保留至少一个可用平台管理员" in error["message"]

    await db_session.refresh(admin)
    assert admin.status == "active"
    assert admin.username == "only_platform_admin"
    assert admin.email == "only_platform_admin@example.com"
    assert admin.email_hash == original_hash
    assert admin.phone == "13800138000"

    contact = (
        await db_session.execute(
            select(EmergencyContact).where(EmergencyContact.user_id == admin.id)
        )
    ).scalar_one()
    assert contact.name == "紧急联系人甲"
    assert contact.phone == "13900139000"

    session_row = (
        await db_session.execute(
            select(RefreshTokenSession).where(RefreshTokenSession.jti == "jti-last-admin")
        )
    ).scalar_one()
    assert session_row.revoked_at is None

    rejected = await _audit_rows(db_session, "gdpr.account.delete_rejected", admin.id)
    assert len(rejected) == 1
    assert rejected[0].operator_id == admin.id
    detail = rejected[0].detail or ""
    assert "ACCOUNT_LAST_ADMIN" in detail
    assert "rejected" in detail
    assert PASSWORD not in detail
    assert "only_platform_admin@example.com" not in detail
    assert "13800138000" not in detail
    assert await _audit_rows(db_session, "gdpr.account.deleted", admin.id) == []


@pytest.mark.asyncio
async def test_delete_one_of_two_admins_succeeds_and_remaining_can_login(
    client: TestClient, db_session, as_role
):
    keeper = await _create_user(db_session, "keeper_admin", role="admin")
    removable = await _create_user(db_session, "removable_admin", role="admin")
    await db_session.commit()

    as_role("admin", removable.id)
    response = client.post(
        "/api/v1/user/gdpr/delete",
        json={"password": PASSWORD, "confirm": True},
    )
    assert response.status_code == 200, response.text

    await db_session.refresh(removable)
    assert removable.status == "deleted"
    await db_session.refresh(keeper)
    assert keeper.status == "active"

    login = client.post(
        "/api/v1/auth/login",
        json={"username": "keeper_admin", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text

    deleted_audits = await _audit_rows(
        db_session, "gdpr.account.deleted", removable.id
    )
    assert len(deleted_audits) == 1
    assert (
        await _audit_rows(db_session, "gdpr.account.delete_rejected", removable.id)
        == []
    )


@pytest.mark.asyncio
async def test_admin_endpoint_deleting_other_admin_uses_shared_invariant(
    client: TestClient, db_session, as_role
):
    actor = await _create_user(db_session, "gdpr_actor_admin", role="admin")
    target = await _create_user(db_session, "gdpr_target_admin", role="admin")
    await db_session.commit()

    as_role("admin", actor.id)
    response = client.post(
        f"/api/v1/admin/gdpr/delete/{target.id}",
        json={"confirm": True, "reason": "管理员离职，账号回收"},
    )
    assert response.status_code == 200, response.text

    await db_session.refresh(target)
    assert target.status == "deleted"
    await db_session.refresh(actor)
    assert actor.status == "active"

    dual = (
        await db_session.execute(
            select(OperationLog).where(
                OperationLog.target_id == target.id,
                OperationLog.action_type.in_(
                    ["gdpr.account.deleted", "admin.gdpr.delete_user"]
                ),
            )
        )
    ).scalars().all()
    assert {log.action_type for log in dual} == {
        "gdpr.account.deleted",
        "admin.gdpr.delete_user",
    }


@pytest.mark.asyncio
async def test_non_admin_self_delete_is_unaffected(
    client: TestClient, db_session, as_role
):
    user = await _create_user(db_session, "plain_gdpr_user")
    counselor = await _create_user(db_session, "gdpr_counselor", role="counselor")
    await db_session.commit()

    for target, role in ((user, "user"), (counselor, "counselor")):
        as_role(role, target.id)
        response = client.post(
            "/api/v1/user/gdpr/delete",
            json={"password": PASSWORD, "confirm": True},
        )
        assert response.status_code == 200, response.text
        await db_session.refresh(target)
        assert target.status == "deleted"


@pytest.mark.asyncio
async def test_serial_second_deletion_is_rejected_after_first_commit(tmp_path):
    """SQLite 串行：第一个事务删除成功后，第二个事务必须在锁内重新计数。"""
    from app.services.gdpr_service import GDPRService

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'gdpr_last_admin.db').as_posix()}",
        poolclass=NullPool,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as setup:
            setup.add(Tenant(id=1, name="测试租户", code="gdpr-last-admin", status="active"))
            first = await _create_user(setup, "serial_admin_first", role="admin")
            second = await _create_user(setup, "serial_admin_second", role="admin")
            first_id, second_id = first.id, second.id
            await setup.commit()

        async with factory() as session_one:
            result = await GDPRService(session_one).anonymize_user(
                first_id, password_confirm=None
            )
            assert result["user_id"] == first_id

        async with factory() as session_two:
            with pytest.raises(ServiceError) as exc_info:
                await GDPRService(session_two).anonymize_user(
                    second_id, password_confirm=None
                )
            assert exc_info.value.code == "ACCOUNT_LAST_ADMIN"
            assert exc_info.value.status_code == 409

        async with factory() as verify:
            remaining = await verify.get(User, second_id)
            removed = await verify.get(User, first_id)
            assert remaining.status == "active"
            assert removed.status == "deleted"
            rejected = await _audit_rows(
                verify, "gdpr.account.delete_rejected", second_id
            )
            assert len(rejected) == 1
            assert await _audit_rows(verify, "gdpr.account.deleted", second_id) == []
    finally:
        await engine.dispose()


POSTGRES_URL = os.environ.get("BYSJ_POSTGRES_URL") or os.environ.get(
    "TEST_POSTGRES_DATABASE_URL"
)


@pytest.mark.skipif(
    not POSTGRES_URL,
    reason="需要一次性 PostgreSQL 测试库（BYSJ_POSTGRES_URL）验证双会话并发",
)
@pytest.mark.asyncio
async def test_concurrent_self_deletion_keeps_one_admin_on_postgres():
    """PostgreSQL 双会话并发：两个 admin 同时自删，只能成功一个。

    环境变量指向**可丢弃的测试库**（表不存在时会自动创建，仅用于本地/CI 验证）。
    """
    from app.services.gdpr_service import GDPRService

    assert POSTGRES_URL
    engine = create_async_engine(POSTGRES_URL, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    suffix = f"pg{os.getpid()}"
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as setup:
            if await setup.get(Tenant, 1) is None:
                setup.add(
                    Tenant(id=1, name="测试租户", code=f"pg-{suffix}", status="active")
                )
                await setup.flush()
            first = await _create_user(setup, f"pg_admin_a_{suffix}", role="admin")
            second = await _create_user(setup, f"pg_admin_b_{suffix}", role="admin")
            first_id, second_id = first.id, second.id
            await setup.commit()

        async def _attempt(user_id: int) -> str:
            async with factory() as session:
                try:
                    await GDPRService(session).anonymize_user(
                        user_id, password_confirm=None
                    )
                    return "ok"
                except ServiceError as exc:
                    return exc.code

        results = await asyncio.gather(_attempt(first_id), _attempt(second_id))
        assert sorted(results) == ["ACCOUNT_LAST_ADMIN", "ok"]

        async with factory() as verify:
            survivors = (
                await verify.execute(
                    select(User.id).where(
                        User.id.in_({first_id, second_id}),
                        User.status == "active",
                    )
                )
            ).scalars().all()
            assert len(survivors) == 1
            for user_id in (first_id, second_id):
                await verify.execute(
                    OperationLog.__table__.delete().where(
                        OperationLog.target_id == user_id
                    )
                )
                await verify.execute(
                    RefreshTokenSession.__table__.delete().where(
                        RefreshTokenSession.user_id == user_id
                    )
                )
            await verify.execute(
                UserProfile.__table__.delete().where(
                    UserProfile.user_id.in_({first_id, second_id})
                )
            )
            await verify.execute(
                User.__table__.delete().where(User.id.in_({first_id, second_id}))
            )
            await verify.commit()
    finally:
        await engine.dispose()
