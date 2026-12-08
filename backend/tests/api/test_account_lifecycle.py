"""管理员账号生命周期：token 版本、强制改密与管理操作。

本文件使用真实 ``get_current_user``（而非 conftest 的角色覆盖），
每个用例自行创建用户并签发带版本的 access token。
"""
from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from app.core.deps import get_current_user
from app.core.pii_crypto import compute_blind_index
from app.core.security import create_access_token, get_password_hash
from app.main import app
from app.models.admin import OperationLog
from app.models.auth import RefreshTokenSession
from app.models.counselor import CounselorProfile
from app.models.tenant import Tenant
from app.models.user import User, UserProfile

PASSWORD = "StrongPass123!"
_DEFAULT_PASSWORD_HASH = get_password_hash(PASSWORD)


async def _create_user(
    db,
    username: str,
    *,
    role: str = "user",
    status: str = "active",
    tenant_id: int = 1,
    must_change_password: bool = False,
    token_version: int = 0,
    password: str = PASSWORD,
) -> User:
    user = User(
        username=username,
        email=f"{username}@example.com",
        email_hash=compute_blind_index(f"{username}@example.com", "email"),
        password_hash=(
            _DEFAULT_PASSWORD_HASH if password == PASSWORD else get_password_hash(password)
        ),
        role=role,
        status=status,
        tenant_id=tenant_id,
        must_change_password=must_change_password,
        token_version=token_version,
    )
    db.add(user)
    await db.flush()
    db.add(UserProfile(user_id=user.id, nickname=username))
    await db.flush()
    return user


def _headers(user: User, *, token_version: int | None = None) -> dict[str, str]:
    token = create_access_token(
        {
            "sub": str(user.id),
            "role": user.role,
            "tenant_id": user.tenant_id,
            "ver": user.token_version if token_version is None else token_version,
        }
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def real_auth():
    app.dependency_overrides.pop(get_current_user, None)
    yield
    # autouse fixture 会在下一个用例重新安装；这里只需避免影响同用例后续请求。
    app.dependency_overrides.pop(get_current_user, None)


@pytest.mark.asyncio
async def test_token_version_invalidates_access_and_refresh(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    user = await _create_user(db_session, "version_user")
    await db_session.commit()
    old_access = create_access_token(
        {"sub": str(user.id), "role": user.role, "tenant_id": 1, "ver": 0}
    )
    old_refresh = create_refresh_token_for_test(user, jti="jti-version-old")
    db_session.add(
        RefreshTokenSession(
            user_id=user.id,
            jti="jti-version-old",
            expires_at=datetime(2099, 1, 1),
        )
    )
    await db_session.commit()

    assert client.get(
        "/api/v1/auth/profile", headers={"Authorization": f"Bearer {old_access}"}
    ).status_code == 200

    user.token_version = 1
    await db_session.commit()

    stale = client.get(
        "/api/v1/auth/profile", headers={"Authorization": f"Bearer {old_access}"}
    )
    assert stale.status_code == 401
    assert "失效" in stale.json()["message"]

    refreshed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_refresh}
    )
    assert refreshed.status_code == 401

    new_access = create_access_token(
        {"sub": str(user.id), "role": user.role, "tenant_id": 1, "ver": 1}
    )
    assert client.get(
        "/api/v1/auth/profile", headers={"Authorization": f"Bearer {new_access}"}
    ).status_code == 200


def create_refresh_token_for_test(user: User, *, jti: str) -> str:
    from app.core.security import create_refresh_token

    return create_refresh_token(
        {
            "sub": str(user.id),
            "role": user.role,
            "tenant_id": user.tenant_id,
            "ver": user.token_version,
        },
        jti=jti,
    )


@pytest.mark.asyncio
async def test_legacy_token_without_version_works_only_at_zero(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    user = await _create_user(db_session, "legacy_version_user")
    await db_session.commit()
    legacy = create_access_token({"sub": str(user.id), "role": user.role})
    assert client.get(
        "/api/v1/auth/profile", headers={"Authorization": f"Bearer {legacy}"}
    ).status_code == 200

    user.token_version = 2
    await db_session.commit()
    assert client.get(
        "/api/v1/auth/profile", headers={"Authorization": f"Bearer {legacy}"}
    ).status_code == 401


@pytest.mark.asyncio
async def test_websocket_rejects_stale_token_version(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    user = await _create_user(db_session, "ws_version_user", token_version=1)
    await db_session.commit()
    stale = create_access_token(
        {"sub": str(user.id), "role": user.role, "tenant_id": 1, "ver": 0}
    )
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(f"/ws/{user.id}") as ws:
            ws.send_text('{"type":"auth","token":"%s"}' % stale)
            ws.receive_json()
    assert exc_info.value.code == 4001
    assert "失效" in exc_info.value.reason


@pytest.mark.asyncio
async def test_websocket_rejects_password_change_required(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    user = await _create_user(
        db_session, "ws_forced_user", must_change_password=True
    )
    await db_session.commit()
    headers = _headers(user)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(f"/ws/{user.id}") as ws:
            ws.send_text('{"type":"auth","token":"%s"}' % headers["Authorization"].removeprefix("Bearer "))
            ws.receive_json()
    assert exc_info.value.code == 4003
    assert "修改临时密码" in exc_info.value.reason


@pytest.mark.asyncio
async def test_must_change_password_blocks_business_but_allows_profile_and_change(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    user = await _create_user(
        db_session, "forced_user", must_change_password=True
    )
    await db_session.commit()
    headers = _headers(user)

    blocked = client.get("/api/v1/user/content/", headers=headers)
    assert blocked.status_code == 403
    error = blocked.json()["error"]
    assert error["code"] == "PASSWORD_CHANGE_REQUIRED"

    profile = client.get("/api/v1/auth/profile", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["data"]["must_change_password"] is True

    wrong = client.put(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"old_password": "wrong-password", "new_password": "NewStrongPass456!"},
    )
    assert wrong.status_code == 400

    changed = client.put(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"old_password": PASSWORD, "new_password": "NewStrongPass456!"},
    )
    assert changed.status_code == 200
    await db_session.refresh(user)
    assert user.must_change_password is False
    assert user.token_version == 1


@pytest.mark.asyncio
async def test_login_exposes_must_change_flag_and_refresh_keeps_restriction(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    await _create_user(
        db_session, "temporary_user", must_change_password=True
    )
    await db_session.commit()

    login = client.post(
        "/api/v1/auth/login",
        json={"username": "temporary_user", "password": PASSWORD},
    )
    assert login.status_code == 200
    data = login.json()["data"]
    assert data["user"]["must_change_password"] is True

    refresh = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": client.cookies.get("refresh_token")}
    )
    assert refresh.status_code == 200
    access = refresh.json()["data"]["access_token"]
    blocked = client.get(
        "/api/v1/user/content/", headers={"Authorization": f"Bearer {access}"}
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"


async def _tenant(db, tenant_id: int, code: str) -> Tenant:
    tenant = await db.get(Tenant, tenant_id)
    if tenant is None:
        tenant = Tenant(id=tenant_id, name=f"租户{tenant_id}", code=code, status="active")
        db.add(tenant)
        await db.flush()
    return tenant


@pytest.mark.asyncio
async def test_account_list_filters_pagination_masking_and_visibility(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    admin = await _create_user(db_session, "list_admin", role="admin")
    counselor = await _create_user(db_session, "list_counselor", role="counselor")
    normal = await _create_user(db_session, "alice_list_user")
    inactive = await _create_user(db_session, "bob_inactive", status="inactive")
    other_admin = await _create_user(db_session, "other_admin", role="admin")
    await _tenant(db_session, 2, "tenant-two")
    await _create_user(db_session, "cross_tenant", tenant_id=2)
    await db_session.commit()

    response = client.get("/api/v1/admin/accounts", headers=_headers(admin))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 4  # self + counselor + 2 users; no other admin
    by_name = {item["username"]: item for item in data["items"]}
    assert set(by_name) == {"list_admin", "list_counselor", "alice_list_user", "bob_inactive"}
    assert "other_admin" not in by_name
    assert "cross_tenant" not in by_name
    assert "password_hash" not in response.text
    assert "alice_list_user@example.com" not in response.text
    assert by_name["alice_list_user"]["email"].startswith("al*")
    assert "*" in by_name["alice_list_user"]["email"]

    filtered = client.get(
        "/api/v1/admin/accounts?keyword=alice&role=user&status=active&page=1&page_size=1",
        headers=_headers(admin),
    )
    assert filtered.status_code == 200
    assert filtered.json()["data"]["total"] == 1
    assert filtered.json()["data"]["items"][0]["id"] == normal.id

    email_search = client.get(
        "/api/v1/admin/accounts?keyword=alice_list_user@example.com",
        headers=_headers(admin),
    )
    assert email_search.json()["data"]["total"] == 1
    assert email_search.json()["data"]["items"][0]["id"] == normal.id

    admin_probe = client.get(
        "/api/v1/admin/accounts?role=admin", headers=_headers(admin)
    )
    assert admin_probe.status_code == 200
    assert admin_probe.json()["data"]["total"] == 1
    assert admin_probe.json()["data"]["items"][0]["id"] == admin.id

    super_admin = await _create_user(db_session, "super_list", role="super_admin")
    await db_session.commit()
    super_response = client.get("/api/v1/admin/accounts", headers=_headers(super_admin))
    assert super_response.status_code == 200
    assert other_admin.id in {item["id"] for item in super_response.json()["data"]["items"]}
    assert super_admin.id in {item["id"] for item in super_response.json()["data"]["items"]}
    assert counselor.id in {item["id"] for item in super_response.json()["data"]["items"]}
    assert inactive.id in {item["id"] for item in super_response.json()["data"]["items"]}


@pytest.mark.asyncio
async def test_account_create_role_matrix_profiles_conflicts_and_audit(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    admin = await _create_user(db_session, "creator_admin", role="admin")
    super_admin = await _create_user(db_session, "creator_super", role="super_admin")
    await db_session.commit()

    forbidden_admin = client.post(
        "/api/v1/admin/accounts",
        headers=_headers(admin),
        json={
            "username": "created_admin_by_admin",
            "email": "created_admin@example.com",
            "password": PASSWORD,
            "role": "admin",
        },
    )
    assert forbidden_admin.status_code == 403
    super_forbidden = client.post(
        "/api/v1/admin/accounts",
        headers=_headers(super_admin),
        json={
            "username": "created_super",
            "email": "created_super@example.com",
            "password": PASSWORD,
            "role": "super_admin",
        },
    )
    assert super_forbidden.status_code == 422

    created = client.post(
        "/api/v1/admin/accounts",
        headers=_headers(admin),
        json={
            "username": "created_counselor",
            "email": "created_counselor@example.com",
            "password": PASSWORD,
            "role": "counselor",
            "license_number": "LIC-001",
            "specialty": "anxiety",
        },
    )
    assert created.status_code == 200, created.text
    created_id = created.json()["data"]["id"]
    assert created.json()["data"]["must_change_password"] is True
    profile = (
        await db_session.execute(
            select(CounselorProfile).where(CounselorProfile.user_id == created_id)
        )
    ).scalar_one()
    assert profile.license_number == "LIC-001"
    assert (
        await db_session.execute(
            select(UserProfile).where(UserProfile.user_id == created_id)
        )
    ).scalar_one()

    duplicate = client.post(
        "/api/v1/admin/accounts",
        headers=_headers(admin),
        json={
            "username": "created_counselor",
            "email": "another@example.com",
            "password": PASSWORD,
            "role": "user",
        },
    )
    assert duplicate.status_code == 409
    duplicate_email = client.post(
        "/api/v1/admin/accounts",
        headers=_headers(admin),
        json={
            "username": "another_name",
            "email": "CREATED_counselor@example.com",
            "password": PASSWORD,
            "role": "user",
        },
    )
    assert duplicate_email.status_code == 409

    admin_created = client.post(
        "/api/v1/admin/accounts",
        headers=_headers(super_admin),
        json={
            "username": "created_admin_by_super",
            "email": "created_admin_ok@example.com",
            "password": PASSWORD,
            "role": "admin",
        },
    )
    assert admin_created.status_code == 200, admin_created.text

    audit = (
        await db_session.execute(
            select(OperationLog).where(
                OperationLog.action_type == "admin_account_create",
                OperationLog.target_id == created_id,
            )
        )
    ).scalar_one()
    assert audit.operator_id == admin.id
    assert audit.tenant_id == 1
    assert PASSWORD not in audit.detail
    assert "password" not in audit.detail.lower()
    assert "created_counselor@example.com" not in audit.detail


@pytest.mark.asyncio
async def test_non_platform_and_cross_tenant_admins_cannot_list_accounts(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    normal = await _create_user(db_session, "normal_forbidden")
    counselor = await _create_user(db_session, "counselor_forbidden", role="counselor")
    await _tenant(db_session, 2, "tenant-admin")
    tenant_admin = await _create_user(db_session, "tenant_two_admin", role="admin", tenant_id=2)
    await db_session.commit()

    for actor in (normal, counselor):
        response = client.get("/api/v1/admin/accounts", headers=_headers(actor))
        assert response.status_code == 403

    cross_headers = _headers(tenant_admin)
    cross_headers["X-Tenant-ID"] = "2"
    response = client.get("/api/v1/admin/accounts", headers=cross_headers)
    assert response.status_code == 403

    forged_default = _headers(tenant_admin)
    forged_default["X-Tenant-ID"] = "1"
    response = client.get("/api/v1/admin/accounts", headers=forged_default)
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_status_role_reset_invalidate_sessions_and_write_safe_audit(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    admin = await _create_user(db_session, "mutation_admin", role="admin")
    target = await _create_user(db_session, "mutation_user")
    await db_session.commit()
    old_token = create_access_token(
        {"sub": str(target.id), "role": "user", "tenant_id": 1, "ver": 0}
    )
    old_refresh = create_refresh_token_for_test(target, jti="jti-before-mutation")
    db_session.add(
        RefreshTokenSession(
            user_id=target.id,
            jti="jti-before-mutation",
            expires_at=datetime(2099, 1, 1),
        )
    )
    await db_session.commit()

    disabled = client.patch(
        f"/api/v1/admin/accounts/{target.id}/status",
        headers=_headers(admin),
        json={"status": "inactive"},
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["data"]["status"] == "inactive"
    await db_session.refresh(target)
    assert target.token_version == 1
    assert target.must_change_password is False
    assert client.get(
        "/api/v1/auth/profile", headers={"Authorization": f"Bearer {old_token}"}
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/refresh", json={"refresh_token": old_refresh}
    ).status_code == 401
    disabled_login = client.post(
        "/api/v1/auth/login",
        json={"username": "mutation_user", "password": PASSWORD},
    )
    assert disabled_login.status_code == 401

    enabled = client.patch(
        f"/api/v1/admin/accounts/{target.id}/status",
        headers=_headers(admin),
        json={"status": "active"},
    )
    assert enabled.status_code == 200
    await db_session.refresh(target)
    assert target.token_version == 2
    assert client.get(
        "/api/v1/auth/profile", headers={"Authorization": f"Bearer {old_token}"}
    ).status_code == 401

    role_changed = client.patch(
        f"/api/v1/admin/accounts/{target.id}/role",
        headers=_headers(admin),
        json={"role": "counselor"},
    )
    assert role_changed.status_code == 200, role_changed.text
    await db_session.refresh(target)
    assert target.role == "counselor"
    assert target.token_version == 3
    assert (
        await db_session.execute(
            select(CounselorProfile).where(CounselorProfile.user_id == target.id)
        )
    ).scalar_one()

    reset = client.post(
        f"/api/v1/admin/accounts/{target.id}/reset-password",
        headers=_headers(admin),
        json={"new_password": "TempStrongPass789!"},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["data"]["must_change_password"] is True
    await db_session.refresh(target)
    assert target.token_version == 4
    assert target.must_change_password is True

    login = client.post(
        "/api/v1/auth/login",
        json={"username": "mutation_user", "password": "TempStrongPass789!"},
    )
    assert login.status_code == 200
    assert login.json()["data"]["user"]["must_change_password"] is True

    logs = (
        await db_session.execute(
            select(OperationLog).where(
                OperationLog.target_id == target.id,
                OperationLog.action_type.like("admin_account_%"),
            )
        )
    ).scalars().all()
    assert {log.action_type for log in logs} == {
        "admin_account_status_change",
        "admin_account_role_change",
        "admin_account_password_reset",
    }
    assert all(log.operator_id == admin.id and log.ip_address is not None for log in logs)
    serialized = " ".join(log.detail for log in logs)
    assert "TempStrongPass789!" not in serialized
    assert PASSWORD not in serialized
    assert "password_hash" not in serialized


@pytest.mark.asyncio
async def test_noop_mutation_still_rechecks_actor_after_lock(
    db_session, monkeypatch
):
    from app.services.admin_account_service import AdminAccountService

    actor = await _create_user(db_session, "noop_actor", role="admin")
    target = await _create_user(db_session, "noop_target", status="inactive")
    await db_session.commit()
    service = AdminAccountService(db_session)
    original_lock = service._lock_and_reload

    async def downgrade_before_recheck(locked_actor, locked_target, **kwargs):
        locked_actor.role = "user"
        await db_session.flush()
        await original_lock(locked_actor, locked_target, **kwargs)

    monkeypatch.setattr(service, "_lock_and_reload", downgrade_before_recheck)
    with pytest.raises(Exception) as exc_info:
        await service.update_status(actor, target.id, "inactive", None)
    assert getattr(exc_info.value, "code", None) == "ACCOUNT_NOT_FOUND"

    actor.role = "admin"
    target.role = "user"
    target.status = "active"
    await db_session.commit()

    # 角色相同的提前返回路径同样必须在锁后重新授权。
    target.role = "user"
    await db_session.commit()
    with pytest.raises(Exception) as role_exc:
        await service.update_role(actor, target.id, "user", None)
    assert getattr(role_exc.value, "code", None) == "ACCOUNT_NOT_FOUND"


@pytest.mark.asyncio
async def test_self_and_last_admin_protection(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    admin = await _create_user(db_session, "only_admin", role="admin")
    await db_session.commit()

    for path, payload in (
        (f"/api/v1/admin/accounts/{admin.id}/status", {"status": "inactive"}),
        (f"/api/v1/admin/accounts/{admin.id}/role", {"role": "user"}),
        (f"/api/v1/admin/accounts/{admin.id}/reset-password", {"new_password": "SelfPass123!"}),
    ):
        response = client.patch(path, headers=_headers(admin), json=payload) if path.endswith(("status", "role")) else client.post(path, headers=_headers(admin), json=payload)
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "ACCOUNT_SELF_PROTECTED"

    await db_session.refresh(admin)
    assert admin.status == "active" and admin.role == "admin" and admin.token_version == 0

    super_admin = await _create_user(db_session, "second_super", role="super_admin")
    await db_session.commit()
    # super_admin 对自己同样走明确的自我保护，而不是 404。
    super_self = client.patch(
        f"/api/v1/admin/accounts/{super_admin.id}/status",
        headers=_headers(super_admin),
        json={"status": "inactive"},
    )
    assert super_self.status_code == 409
    assert super_self.json()["error"]["code"] == "ACCOUNT_SELF_PROTECTED"

    # 存在第二个 active 管理员时，super_admin 可以正常降级 admin 目标。
    allowed = client.patch(
        f"/api/v1/admin/accounts/{admin.id}/role",
        headers=_headers(super_admin),
        json={"role": "counselor"},
    )
    assert allowed.status_code == 200, allowed.text
    await db_session.refresh(admin)
    assert admin.role == "counselor"

    # 直接验证“目标是最后一个 active 管理员”的服务不变量。此时只剩
    # super_admin；该分支也拦截并发变更后可能出现的双零结果。
    from app.services.admin_account_service import AdminAccountService

    with pytest.raises(Exception) as exc_info:
        await AdminAccountService(db_session)._assert_not_last_active_admin(super_admin)
    assert getattr(exc_info.value, "code", None) == "ACCOUNT_LAST_ADMIN"
    await db_session.rollback()


@pytest.mark.asyncio
async def test_target_authorization_matrix_and_cross_tenant_hidden(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    admin = await _create_user(db_session, "scope_admin", role="admin")
    super_admin = await _create_user(db_session, "scope_super", role="super_admin")
    target_admin = await _create_user(db_session, "scope_target_admin", role="admin")
    target_super = await _create_user(db_session, "scope_target_super", role="super_admin")
    target_user = await _create_user(db_session, "scope_target_user")
    await _tenant(db_session, 2, "scope-tenant")
    cross = await _create_user(db_session, "scope_cross", tenant_id=2)
    await db_session.commit()

    admin_cannot_manage_admin = client.patch(
        f"/api/v1/admin/accounts/{target_admin.id}/status",
        headers=_headers(admin),
        json={"status": "inactive"},
    )
    assert admin_cannot_manage_admin.status_code == 404
    super_cannot_manage_super = client.patch(
        f"/api/v1/admin/accounts/{target_super.id}/role",
        headers=_headers(super_admin),
        json={"role": "user"},
    )
    assert super_cannot_manage_super.status_code == 404
    for actor in (admin, super_admin):
        cross_response = client.post(
            f"/api/v1/admin/accounts/{cross.id}/reset-password",
            headers=_headers(actor),
            json={"new_password": "CrossPass123!"},
        )
        assert cross_response.status_code == 404
    missing = client.patch(
        "/api/v1/admin/accounts/999999/status",
        headers=_headers(super_admin),
        json={"status": "inactive"},
    )
    assert missing.status_code == 404

    admin_can_manage_user = client.patch(
        f"/api/v1/admin/accounts/{target_user.id}/role",
        headers=_headers(admin),
        json={"role": "counselor"},
    )
    assert admin_can_manage_user.status_code == 200
    super_can_manage_admin = client.patch(
        f"/api/v1/admin/accounts/{target_admin.id}/role",
        headers=_headers(super_admin),
        json={"role": "counselor"},
    )
    assert super_can_manage_admin.status_code == 200
    await db_session.refresh(target_admin)
    assert target_admin.role == "counselor"


@pytest.mark.asyncio
async def test_create_with_two_distinct_conflicts_returns_409(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    admin = await _create_user(db_session, "dual_conflict_admin", role="admin")
    await _create_user(db_session, "used_name")
    await _create_user(db_session, "other_email")
    await db_session.commit()
    before = len((await db_session.execute(select(User.id))).scalars().all())

    response = client.post(
        "/api/v1/admin/accounts",
        headers=_headers(admin),
        json={
            "username": "used_name",
            "email": "other_email@example.com",
            "password": PASSWORD,
            "role": "user",
        },
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "ACCOUNT_ALREADY_EXISTS"
    after = len((await db_session.execute(select(User.id))).scalars().all())
    assert after == before


@pytest.mark.asyncio
async def test_password_validation_errors_never_echo_secret(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    admin = await _create_user(db_session, "validation_admin", role="admin")
    target = await _create_user(db_session, "validation_target")
    await db_session.commit()
    long_secret = "超长临时密码" * 12

    create = client.post(
        "/api/v1/admin/accounts",
        headers=_headers(admin),
        json={
            "username": "invalid_password_user",
            "email": "invalid_password@example.com",
            "password": long_secret,
            "role": "user",
        },
    )
    reset = client.post(
        f"/api/v1/admin/accounts/{target.id}/reset-password",
        headers=_headers(admin),
        json={"new_password": long_secret},
    )
    change = client.put(
        "/api/v1/auth/change-password",
        headers=_headers(target),
        json={"old_password": PASSWORD, "new_password": long_secret},
    )
    for response in (create, reset, change):
        assert response.status_code == 422, response.text
        body = response.text
        assert long_secret not in body
        assert PASSWORD not in body
        assert "password_hash" not in body
        errors = response.json()["error"]["details"]["errors"]
        assert errors
        assert all("input" not in error and "ctx" not in error for error in errors)


@pytest.mark.asyncio
async def test_validation_missing_other_field_does_not_echo_whole_secret_body(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    admin = await _create_user(db_session, "validation_root_admin", role="admin")
    await db_session.commit()
    password = "RootBodySecret123!"
    reset_token = "root-body-reset-token-0123456789abcdef"
    verification_code = "654321"
    shadow_secret = "UnknownCredentialShadowValue987654321"

    responses = [
        client.post(
            "/api/v1/admin/accounts",
            headers=_headers(admin),
            json={"username": "missing_email", "password": password, "role": "user"},
        ),
        client.post(
            "/api/v1/auth/login",
            json={
                "password": password,
                "password_hash": shadow_secret,
                "newPassword": shadow_secret,
                "resetToken": shadow_secret,
                "verificationCode": shadow_secret,
                "accessToken": shadow_secret,
                "refreshToken": shadow_secret,
                "clientSecret": shadow_secret,
                "nested": [{"arbitraryCredential": shadow_secret}],
            },
        ),
        client.post(
            "/api/v1/auth/reset-password",
            json={
                "new_password": password,
                "reset_token": reset_token,
                "verification_code": verification_code,
            },
        ),
        client.post(
            "/api/v1/auth/reset-password",
            json={
                "email": "someone@example.com",
                "new_password": password,
                "verification_code": "not-six-digits",
            },
        ),
    ]
    for response in responses:
        assert response.status_code == 422, response.text
        assert password not in response.text
        assert reset_token not in response.text
        assert verification_code not in response.text
        assert shadow_secret not in response.text

    # 普通字段的错误定位和类型仍保留，不能为脱敏把整个 errors 清空。
    login_errors = responses[1].json()["error"]["details"]["errors"]
    assert any("username" in error.get("loc", ()) for error in login_errors)
    assert all(set(error) <= {"type", "loc", "msg"} for error in login_errors)


@pytest.mark.asyncio
async def test_account_list_pagination_bounds_empty_and_deleted_exclusion(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    admin = await _create_user(db_session, "page_admin", role="admin")
    for index in range(24):
        await _create_user(db_session, f"page_user_{index:02d}")
    await _create_user(db_session, "page_deleted", status="deleted")
    await db_session.commit()

    default_page = client.get("/api/v1/admin/accounts", headers=_headers(admin))
    assert default_page.status_code == 200, default_page.text
    default_data = default_page.json()["data"]
    assert default_data["page"] == 1
    assert default_data["page_size"] == 20
    assert len(default_data["items"]) == 20
    assert default_data["total"] == 25  # admin + 24 users; deleted excluded

    second_page = client.get(
        "/api/v1/admin/accounts?page=2", headers=_headers(admin)
    )
    second_data = second_page.json()["data"]
    assert len(second_data["items"]) == 5
    first_ids = {item["id"] for item in default_data["items"]}
    assert first_ids.isdisjoint(item["id"] for item in second_data["items"])

    max_page = client.get(
        "/api/v1/admin/accounts?page_size=100", headers=_headers(admin)
    )
    assert max_page.status_code == 200
    assert len(max_page.json()["data"]["items"]) == 25
    assert all(item["status"] != "deleted" for item in max_page.json()["data"]["items"])

    too_large = client.get(
        "/api/v1/admin/accounts?page_size=101", headers=_headers(admin)
    )
    assert too_large.status_code == 422

    empty = client.get(
        "/api/v1/admin/accounts?keyword=no-such-account-xyz",
        headers=_headers(admin),
    )
    assert empty.status_code == 200
    assert empty.json()["data"] == {
        "items": [],
        "total": 0,
        "page": 1,
        "page_size": 20,
    }


@pytest.mark.asyncio
async def test_account_list_profile_queries_are_constant_time(
    client: TestClient, db_session, db_connection, real_auth, memory_blocklist
):
    from sqlalchemy import event

    admin = await _create_user(db_session, "query_count_admin", role="admin")
    for index in range(20):
        created = await _create_user(db_session, f"query_count_user_{index:02d}")
        if index % 2 == 0:
            db_session.add(
                CounselorProfile(
                    user_id=created.id, license_number=None, specialty=None
                )
            )
    await db_session.commit()
    headers = _headers(admin)

    statements: list[str] = []

    def count_statement(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(db_connection.sync_engine, "before_cursor_execute", count_statement)
    try:
        response = client.get(
            "/api/v1/admin/accounts?page_size=1", headers=headers
        )
        assert response.status_code == 200
        one_row_queries = len(statements)
        statements.clear()
        response = client.get(
            "/api/v1/admin/accounts?page_size=20", headers=headers
        )
        assert response.status_code == 200
        assert len(response.json()["data"]["items"]) == 20
        many_rows_queries = len(statements)
    finally:
        event.remove(db_connection.sync_engine, "before_cursor_execute", count_statement)

    # 鉴权等固定查询也计入总数，但 1 行与 20 行必须完全相同；资料和咨询师
    # 标识均使用 IN 批量查询，不得随返回行数产生额外 SELECT。
    assert one_row_queries > 0
    assert many_rows_queries == one_row_queries, statements


@pytest.mark.asyncio
async def test_create_account_rejects_weak_password_and_created_user_can_login(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    admin = await _create_user(db_session, "login_create_admin", role="admin")
    await db_session.commit()
    weak_password = "Zq7!"
    weak = client.post(
        "/api/v1/admin/accounts",
        headers=_headers(admin),
        json={
            "username": "weak_created_user",
            "email": "weak_created@example.com",
            "password": weak_password,
            "role": "user",
        },
    )
    assert weak.status_code == 422
    assert weak_password not in weak.text
    assert "input" not in weak.json()["error"]["details"]["errors"][0]

    temporary_password = "CreatedTempPass789!"
    created = client.post(
        "/api/v1/admin/accounts",
        headers=_headers(admin),
        json={
            "username": "login_created_user",
            "email": "login_created@example.com",
            "password": temporary_password,
            "role": "user",
        },
    )
    assert created.status_code == 200, created.text
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "login_created_user", "password": temporary_password},
    )
    assert login.status_code == 200, login.text
    login_data = login.json()["data"]
    assert login_data["user"]["must_change_password"] is True
    access = login_data["access_token"]
    blocked = client.get(
        "/api/v1/user/content/", headers={"Authorization": f"Bearer {access}"}
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"


@pytest.mark.asyncio
async def test_every_account_endpoint_enforces_role_and_target_matrix(
    client: TestClient, db_session, real_auth, memory_blocklist
):
    await _tenant(db_session, 2, "matrix-tenant")
    actors = {
        role: await _create_user(db_session, f"matrix_actor_{role}", role=role)
        for role in ("user", "counselor", "admin", "super_admin")
    }
    cross_tenant_admin = await _create_user(
        db_session, "matrix_cross_tenant_admin", role="admin", tenant_id=2
    )
    await db_session.commit()

    endpoints = ("list", "create", "status", "role", "reset")
    expected: dict[str, dict[str, str]] = {
        "user": {name: "403" for name in endpoints},
        "counselor": {name: "403" for name in endpoints},
        "admin": {
            "list": "200",
            "create": "200",
            "status": "200",
            "role": "200",
            "reset": "200",
        },
        "super_admin": {
            "list": "200",
            "create": "200",
            "status": "200",
            "role": "200",
            "reset": "200",
        },
    }

    for actor_role, actor in actors.items():
        headers = _headers(actor)
        list_response = client.get("/api/v1/admin/accounts", headers=headers)
        assert str(list_response.status_code) == expected[actor_role]["list"]

        for create_role in ("user", "counselor", "admin", "super_admin"):
            create_response = client.post(
                "/api/v1/admin/accounts",
                headers=headers,
                json={
                    "username": f"matrix_created_{actor_role}_{create_role}",
                    "email": f"matrix_created_{actor_role}_{create_role}@example.com",
                    "password": PASSWORD,
                    "role": create_role,
                },
            )
            if actor_role in ("user", "counselor"):
                expected_create = 403
            elif create_role == "super_admin":
                expected_create = 422
            elif create_role == "admin" and actor_role == "admin":
                expected_create = 403
            else:
                expected_create = 200
            assert create_response.status_code == expected_create, (
                actor_role,
                create_role,
                create_response.status_code,
                create_response.text,
            )

        for target_role in ("user", "counselor", "admin", "super_admin"):
            for operation in ("status", "role", "reset"):
                target = await _create_user(
                    db_session,
                    f"matrix_{actor_role}_{target_role}_{operation}",
                    role=target_role,
                )
                await db_session.commit()
                if operation == "status":
                    response = client.patch(
                        f"/api/v1/admin/accounts/{target.id}/status",
                        headers=headers,
                        json={"status": "inactive"},
                    )
                elif operation == "role":
                    response = client.patch(
                        f"/api/v1/admin/accounts/{target.id}/role",
                        headers=headers,
                        json={"role": "user"},
                    )
                else:
                    response = client.post(
                        f"/api/v1/admin/accounts/{target.id}/reset-password",
                        headers=headers,
                        json={"new_password": "ResetMatrixPass123!"},
                    )

                if actor_role in ("user", "counselor"):
                    expected_status = 403
                elif actor.id == target.id:
                    expected_status = 409
                elif target_role == "super_admin":
                    expected_status = 404
                elif target_role == "admin" and actor_role == "admin":
                    expected_status = 404
                else:
                    expected_status = 200
                assert response.status_code == expected_status, (
                    actor_role,
                    target_role,
                    operation,
                    response.status_code,
                    response.text,
                )

    # 跨租户 admin 即使伪造平台租户头，也不能访问任何账号端点。
    cross_headers = _headers(cross_tenant_admin)
    cross_headers["X-Tenant-ID"] = "1"
    cross_target = await _create_user(db_session, "matrix_cross_target")
    await db_session.commit()
    assert client.get("/api/v1/admin/accounts", headers=cross_headers).status_code == 403
    assert client.post(
        "/api/v1/admin/accounts",
        headers=cross_headers,
        json={
            "username": "cross_created",
            "email": "cross_created@example.com",
            "password": PASSWORD,
            "role": "user",
        },
    ).status_code == 403
    for path, method, payload in (
        (f"/api/v1/admin/accounts/{cross_target.id}/status", "patch", {"status": "inactive"}),
        (f"/api/v1/admin/accounts/{cross_target.id}/role", "patch", {"role": "counselor"}),
        (
            f"/api/v1/admin/accounts/{cross_target.id}/reset-password",
            "post",
            {"new_password": "CrossResetPass123!"},
        ),
    ):
        response = getattr(client, method)(path, headers=cross_headers, json=payload)
        assert response.status_code == 403

    # 平台 admin 对其他租户目标统一 404，三个目标操作均不泄露存在性。
    platform_admin = actors["admin"]
    foreign_target = await _create_user(db_session, "matrix_foreign_target", tenant_id=2)
    await db_session.commit()
    for path, method, payload in (
        (f"/api/v1/admin/accounts/{foreign_target.id}/status", "patch", {"status": "inactive"}),
        (f"/api/v1/admin/accounts/{foreign_target.id}/role", "patch", {"role": "counselor"}),
        (
            f"/api/v1/admin/accounts/{foreign_target.id}/reset-password",
            "post",
            {"new_password": "ForeignResetPass123!"},
        ),
    ):
        response = getattr(client, method)(path, headers=_headers(platform_admin), json=payload)
        assert response.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("external_role", "expected_status", "expected_code"),
    [
        (None, 401, "ACCOUNT_SESSION_STALE"),
        ("user", 404, "ACCOUNT_NOT_FOUND"),
    ],
    ids=["external-token-version", "external-role-downgrade"],
)
async def test_noop_mutation_reloads_external_actor_change_at_lock_boundary(
    tmp_path,
    monkeypatch,
    external_role,
    expected_status,
    expected_code,
):
    """独立连接在初查后提交变更，旧 Session 不得凭身份映射绕过锁后复核。"""
    from types import SimpleNamespace

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool
    from sqlalchemy.sql.elements import TextClause

    from app.models import Base
    from app.services.admin_account_service import AdminAccountService

    db_path = tmp_path / "lock_reload_race.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path.as_posix()}", poolclass=NullPool
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with session_factory() as setup:
            setup.add(Tenant(id=1, name="测试租户", code="lock-race", status="active"))
            actor = await _create_user(setup, "external_race_actor", role="admin")
            target = await _create_user(
                setup, "external_race_target", status="inactive"
            )
            actor_id, target_id = actor.id, target.id
            await setup.commit()

        main_db = session_factory()
        try:
            actor = await main_db.get(User, actor_id)
            target = await main_db.get(User, target_id)
            service = AdminAccountService(main_db)
            original_execute = main_db.execute
            externally_committed = False

            async def commit_external_change_before_lock(statement, *args, **kwargs):
                nonlocal externally_committed
                is_lock_statement = (
                    isinstance(statement, TextClause)
                    and "UPDATE users SET id = id" in str(statement)
                )
                if is_lock_statement and not externally_committed:
                    externally_committed = True
                    # 结束初查只读事务并保留旧对象属性（expire_on_commit=False），
                    # 避免 SQLite 读快照升级写锁时产生与本测试无关的 BUSY_SNAPSHOT。
                    await main_db.commit()
                    async with session_factory() as other_db:
                        external_actor = await other_db.get(User, actor_id)
                        if external_role is None:
                            external_actor.token_version = 1
                        else:
                            # 单独验证角色复核，避免版本检查先返回 401 掩盖降权。
                            external_actor.role = external_role
                        await other_db.commit()
                return await original_execute(statement, *args, **kwargs)

            monkeypatch.setattr(main_db, "execute", commit_external_change_before_lock)
            request = SimpleNamespace(
                state=SimpleNamespace(token_payload={"ver": 0})
            )
            with pytest.raises(Exception) as exc_info:
                # 目标本来 inactive；若沿用旧 actor 并因 no-op 提前返回，就会错误成功。
                await service.update_status(actor, target_id, "inactive", request)

            assert externally_committed
            assert getattr(exc_info.value, "status_code", None) == expected_status
            assert getattr(exc_info.value, "code", None) == expected_code
            await main_db.rollback()

            async with session_factory() as verify_db:
                unchanged_target = await verify_db.get(User, target_id)
                assert unchanged_target.status == "inactive"
                audit_logs = (
                    await verify_db.execute(
                        select(OperationLog).where(
                            OperationLog.target_id == target_id,
                            OperationLog.action_type.like("admin_account_%"),
                        )
                    )
                ).scalars().all()
                assert audit_logs == []
        finally:
            await main_db.close()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_lock_reload_accepts_transient_identity_without_merging_it(
    db_session,
):
    from types import SimpleNamespace

    from app.services.admin_account_service import AdminAccountService

    persisted_actor = await _create_user(db_session, "reload_real_actor", role="admin")
    target = await _create_user(db_session, "reload_target")
    await db_session.commit()

    # 模拟契约测试/其他鉴权适配器返回未持久化的同 ID 身份。其伪造的高权限
    # 字段不得合并进 Session，锁后授权必须以数据库中的真实角色为准。
    transient_actor = User(
        id=persisted_actor.id,
        username="transient_admin",
        email="transient@example.com",
        password_hash="not-persisted",
        role="super_admin",
        status="active",
        tenant_id=1,
    )
    transient_target = SimpleNamespace(id=target.id)
    service = AdminAccountService(db_session)
    request = SimpleNamespace(state=SimpleNamespace(token_payload={"ver": 0}))
    locked_actor, locked_target = await service._lock_and_reload(
        transient_actor, transient_target, request=request
    )

    assert locked_actor is persisted_actor
    assert locked_target is target
    assert locked_actor.role == "admin"
    assert locked_actor.username == "reload_real_actor"
    assert db_session.in_transaction()


@pytest.mark.asyncio
async def test_lock_reload_missing_actor_is_stale_not_orm_error(db_session):
    from types import SimpleNamespace

    from app.services.admin_account_service import AdminAccountService

    target = await _create_user(db_session, "missing_actor_target")
    await db_session.commit()
    missing_actor = User(
        id=9_876_543,
        username="missing_actor",
        email="missing@example.com",
        password_hash="x",
        role="admin",
        status="active",
        tenant_id=1,
    )
    service = AdminAccountService(db_session)
    request = SimpleNamespace(state=SimpleNamespace(token_payload={"ver": 0}))

    with pytest.raises(Exception) as exc_info:
        await service._lock_and_reload(missing_actor, target, request=request)
    assert getattr(exc_info.value, "code", None) == "ACCOUNT_SESSION_STALE"
    assert getattr(exc_info.value, "status_code", None) == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["status", "role", "reset"])
async def test_admin_mutations_revoke_existing_websocket(
    client: TestClient,
    db_session,
    real_auth,
    memory_blocklist,
    monkeypatch,
    operation: str,
):
    from app.core.ws import ws_manager

    async def no_redis_publish(user_id, message):
        return False

    monkeypatch.setattr(ws_manager, "_publish_to_redis", no_redis_publish)
    admin = await _create_user(db_session, f"ws_admin_{operation}", role="admin")
    target = await _create_user(db_session, f"ws_target_{operation}")
    observer = await _create_user(db_session, f"ws_observer_{operation}")
    await db_session.commit()
    target_token = create_access_token(
        {"sub": str(target.id), "role": "user", "tenant_id": 1, "ver": 0}
    )
    observer_token = create_access_token(
        {"sub": str(observer.id), "role": "user", "tenant_id": 1, "ver": 0}
    )

    with client.websocket_connect(f"/ws/{target.id}") as target_ws:
        target_ws.send_text('{"type":"auth","token":"%s"}' % target_token)
        target_ws.send_text('{"type":"ping"}')
        assert target_ws.receive_json()["type"] == "pong"

        with client.websocket_connect(f"/ws/{observer.id}") as observer_ws:
            observer_ws.send_text('{"type":"auth","token":"%s"}' % observer_token)
            observer_ws.send_text('{"type":"ping"}')
            assert observer_ws.receive_json()["type"] == "pong"

            if operation == "status":
                response = client.patch(
                    f"/api/v1/admin/accounts/{target.id}/status",
                    headers=_headers(admin),
                    json={"status": "inactive"},
                )
            elif operation == "role":
                response = client.patch(
                    f"/api/v1/admin/accounts/{target.id}/role",
                    headers=_headers(admin),
                    json={"role": "counselor"},
                )
            else:
                response = client.post(
                    f"/api/v1/admin/accounts/{target.id}/reset-password",
                    headers=_headers(admin),
                    json={"new_password": "WsTempPass123!"},
                )
            assert response.status_code == 200, response.text

            notice = target_ws.receive_json()
            assert notice["type"] == "session_revoked"
            with pytest.raises(WebSocketDisconnect) as exc_info:
                target_ws.receive_json()
            assert exc_info.value.code == 4001

            observer_ws.send_text('{"type":"ping"}')
            assert observer_ws.receive_json()["type"] == "pong"
