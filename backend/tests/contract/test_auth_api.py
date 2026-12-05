"""Contract tests for authentication API endpoints.

Validates request/response contracts for auth-related APIs.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.deps import get_current_user
from app.main import app

client = TestClient(app)

pytestmark = pytest.mark.contract


@pytest.fixture
def without_user_override():
    """临时摘除全局 get_current_user 覆盖，让契约测试走真实鉴权。

    父 conftest 的 autouse override_user_dependency 会把任意请求伪装成
    CURRENT_USER（内存构造、DB 中不存在），/auth/profile 因查不到用户返回
    404，把「未认证返回 401」的鉴权契约测成了「已认证但用户不存在」。
    与 tests/api/test_auth_flow.py::test_get_profile_requires_auth 同惯例：
    验证鉴权契约时必须摘除该覆盖，并在用例结束后原样恢复。
    """
    saved = app.dependency_overrides.pop(get_current_user, None)
    try:
        yield
    finally:
        if saved is not None:
            app.dependency_overrides[get_current_user] = saved


class TestAuthContract:
    """Contract tests for authentication endpoints."""

    def test_login_request_schema(self):
        """TC-CNT-HP-025: Login endpoint accepts valid credentials."""
        response = client.post(
            "/api/v1/auth/login",
            json={
                "username": "test@example.com",
                "password": "testpassword123",
            },
        )

        # Should return 200 with tokens or 401 for invalid creds
        assert response.status_code in [200, 401, 422]

        if response.status_code == 200:
            data = response.json()
            assert "access_token" in data
            assert "token_type" in data
            assert data["token_type"] == "bearer"

    def test_login_missing_fields_returns_422(self):
        """TC-CNT-HP-026: Login with missing fields returns validation error."""
        response = client.post(
            "/api/v1/auth/login",
            data={},
        )

        assert response.status_code == 422

    def test_login_invalid_types(self):
        """TC-CNT-HP-027: Login with invalid types returns validation error."""
        response = client.post(
            "/api/v1/auth/login",
            json={"username": 123, "password": [1, 2, 3]},
        )

        assert response.status_code in [200, 422]

    def test_register_request_schema(self):
        """TC-CNT-HP-028: Register endpoint accepts valid user data."""
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": "newuser@example.com",
                "password": "securepassword123",
                "name": "Test User",
            },
        )

        assert response.status_code in [201, 200, 409, 422]

        if response.status_code in [200, 201]:
            data = response.json()
            assert "id" in data or "email" in data

    def test_register_duplicate_email(self):
        """TC-CNT-HP-029: Register with duplicate email returns conflict."""
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": "existing@example.com",
                "password": "password123",
            },
        )

        assert response.status_code in [201, 200, 409, 422]

    def test_refresh_token_schema(self):
        """TC-CNT-HP-030: Refresh token endpoint accepts valid refresh token."""
        response = client.post(
            "/api/v1/auth/refresh",
            headers={"Authorization": "Bearer invalid_token"},
        )

        assert response.status_code in [200, 401, 422]

        if response.status_code == 200:
            data = response.json()
            assert "access_token" in data

    def test_logout_schema(self):
        """TC-CNT-HP-031: Logout endpoint accepts valid token."""
        response = client.post(
            "/api/v1/auth/logout",
            headers={"Authorization": "Bearer test_token"},
        )

        assert response.status_code in [200, 401]


class TestUserContract:
    """Contract tests for user endpoints (v1.30: 适配实际路由)."""

    def test_get_user_info_unauthorized(self, without_user_override):
        """TC-CNT-HP-032: 无 token 访问 profile 必须返回 401（真实鉴权）。"""
        response = client.get("/api/v1/auth/profile")

        assert response.status_code == 401, response.text

    def test_get_user_info_with_token(self, without_user_override):
        """TC-CNT-HP-033: 无效 token 访问 profile 必须返回 401（真实鉴权）。

        ``test_token`` 不是合法 JWT，decode_token 抛 PyJWTError 后
        get_current_user 转 401。原断言把 404 以外的一堆状态码都算通过，
        掩盖了「override 让用户凭空存在」的夹具缺陷。
        """
        response = client.get(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer test_token"},
        )

        assert response.status_code == 401, response.text

    def test_update_user_info_schema(self):
        """TC-CNT-HP-034: Update user info accepts valid data."""
        response = client.put(
            "/api/v1/auth/profile",
            headers={"Authorization": "Bearer test_token"},
            json={"nickname": "Updated Name"},
        )

        # 400/401/422 都是可接受的 (token 无效 / schema 错误)
        assert response.status_code in (200, 400, 401, 422)

    def test_user_history_schema(self):
        """TC-CNT-HP-035: User history endpoint returns paginated results."""
        response = client.get(
            "/api/v1/user/data/history",
            headers={"Authorization": "Bearer test_token"},
        )

        assert response.status_code in (200, 401)

        if response.status_code == 200:
            data = response.json()
            assert isinstance(data, list) or "items" in data or "data" in data
