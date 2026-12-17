"""R06：账号最近登录写入（User.last_login_at）回归测试。

覆盖：
1. 登录成功写入 last_login_at（naive UTC，落在本次登录时间窗内）
2. 密码错误不写入（保留原值）
3. refresh token 轮换不改动 last_login_at
4. 禁用账号 / 暂停租户登录被拒时不写入
5. 管理员账号列表返回 last_login_at
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.pii_crypto import compute_blind_index
from app.core.security import get_password_hash
from app.models.auth import RefreshTokenSession
from app.models.tenant import Tenant
from app.models.user import User, UserProfile

PASSWORD = "StrongPass123!"
_PASSWORD_HASH = get_password_hash(PASSWORD)


def _naive_utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def _create_user(
    db,
    username: str,
    *,
    role: str = "user",
    status: str = "active",
    tenant_id: int = 1,
) -> User:
    user = User(
        username=username,
        email=f"{username}@example.com",
        email_hash=compute_blind_index(f"{username}@example.com", "email"),
        password_hash=_PASSWORD_HASH,
        role=role,
        status=status,
        tenant_id=tenant_id,
    )
    db.add(user)
    await db.flush()
    db.add(UserProfile(user_id=user.id, nickname=username))
    await db.flush()
    return user


async def _tenant(db, tenant_id: int, code: str, status: str) -> Tenant:
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        tenant = Tenant(id=tenant_id, name=f"租户{tenant_id}", code=code, status=status)
        db.add(tenant)
        await db.flush()
    return tenant


@pytest.mark.asyncio
async def test_successful_login_sets_last_login_at(
    client: TestClient, db_session
):
    user = await _create_user(db_session, "last_login_user")
    await db_session.commit()
    assert user.last_login_at is None

    before = _naive_utc_now()
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "last_login_user", "password": PASSWORD},
    )
    after = _naive_utc_now()
    assert response.status_code == 200, response.text

    await db_session.refresh(user)
    assert user.last_login_at is not None
    # 数据库口径为 naive UTC；容差覆盖秒级舍入
    assert before - timedelta(seconds=5) <= user.last_login_at <= after + timedelta(seconds=5)

    # 同一次成功登录仍应登记 refresh session（写入与 last_login_at 同事务）
    sessions = (
        await db_session.execute(
            select(RefreshTokenSession).where(RefreshTokenSession.user_id == user.id)
        )
    ).scalars().all()
    assert len(sessions) == 1
    assert user.status == "active"


@pytest.mark.asyncio
async def test_failed_password_does_not_update_last_login_at(
    client: TestClient, db_session
):
    user = await _create_user(db_session, "last_login_bad_pwd")
    original = datetime(2026, 1, 1, 8, 30, 0)
    user.last_login_at = original
    await db_session.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={"username": "last_login_bad_pwd", "password": "WrongPass123!"},
    )
    assert response.status_code == 401

    await db_session.refresh(user)
    assert user.last_login_at == original


@pytest.mark.asyncio
async def test_unknown_user_login_does_not_write_anything(
    client: TestClient, db_session
):
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "no_such_account_at_all", "password": PASSWORD},
    )
    assert response.status_code == 401
    assert (
        await db_session.execute(
            select(User).where(User.username == "no_such_account_at_all")
        )
    ).scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_refresh_token_rotation_does_not_touch_last_login_at(
    client: TestClient, db_session
):
    user = await _create_user(db_session, "last_login_refresh")
    await db_session.commit()

    login = client.post(
        "/api/v1/auth/login",
        json={"username": "last_login_refresh", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text
    await db_session.refresh(user)
    after_login = user.last_login_at
    assert after_login is not None

    refresh_token = client.cookies.get("refresh_token")
    assert refresh_token
    refreshed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": refresh_token}
    )
    assert refreshed.status_code == 200, refreshed.text

    await db_session.refresh(user)
    assert user.last_login_at == after_login


@pytest.mark.asyncio
async def test_disabled_account_login_rejection_keeps_last_login_at(
    client: TestClient, db_session
):
    user = await _create_user(
        db_session, "last_login_disabled", status="inactive"
    )
    await db_session.commit()

    response = client.post(
        "/api/v1/auth/login",
        json={"username": "last_login_disabled", "password": PASSWORD},
    )
    assert response.status_code == 401

    await db_session.refresh(user)
    assert user.last_login_at is None


@pytest.mark.asyncio
async def test_suspended_tenant_login_rejection_keeps_last_login_at(
    client: TestClient, db_session
):
    await _tenant(db_session, 9, "suspended-tenant", "suspended")
    user = await _create_user(db_session, "last_login_suspended", tenant_id=9)
    await db_session.commit()

    response = client.post(
        "/api/v1/auth/login",
        headers={"X-Tenant-ID": "9"},
        json={"username": "last_login_suspended", "password": PASSWORD},
    )
    # 登录端点对所有 ValueError 统一返回 401「用户名或密码错误」，
    # 不向未认证者暴露"租户已暂停"（避免租户状态探测 oracle）。
    assert response.status_code == 401

    await db_session.refresh(user)
    assert user.last_login_at is None


@pytest.mark.asyncio
async def test_admin_account_list_exposes_last_login_at(
    client: TestClient, db_session, as_role, auth_headers
):
    admin = await _create_user(db_session, "last_login_list_admin", role="admin")
    member = await _create_user(db_session, "last_login_list_member")
    await db_session.commit()

    login = client.post(
        "/api/v1/auth/login",
        json={"username": "last_login_list_member", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text

    as_role("admin", admin.id)
    response = client.get("/api/v1/admin/accounts", headers=auth_headers)
    assert response.status_code == 200, response.text
    items = {item["id"]: item for item in response.json()["data"]["items"]}
    assert items[member.id]["last_login_at"] is not None
    parsed = datetime.fromisoformat(items[member.id]["last_login_at"])
    assert parsed.tzinfo is None
