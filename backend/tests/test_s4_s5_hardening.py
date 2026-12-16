"""S4 / S5 回归测试：热路径缓存减少往返与安全加固。

覆盖：
- S4: 认证依赖读取 User 时 joined 加载 Tenant，整条链路只发 1 条 SELECT；
- S4: 金丝雀路由 10s 读缓存命中不查库，写路径 invalidate_cache 后立即回源；
- S5: TRUSTED_PROXIES 支持 CIDR（容器/反代私网网段）且仍防 XFF 伪造；
- S5: BEHIND_REVERSE_PROXY=true 时生产环境强制校验 TRUSTED_PROXIES；
- S5: 账号级登录失败限速的锁定与成功清零。
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.requests import Request


def _http_request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/test",
            "query_string": b"",
            "headers": [],
            "scheme": "http",
            "server": ("testserver", 80),
            "client": ("testclient", 12345),
        }
    )


class TestAuthTenantEagerLoad:
    """S4：get_current_user 不再对 tenants 发第二条 SELECT。"""

    async def test_get_current_user_issues_single_joined_select(self) -> None:
        import app.models  # noqa: F401  确保所有 mapper 注册后 create_all
        from app.core.deps import get_current_user
        from app.core.pii_crypto import compute_blind_index
        from app.core.security import create_access_token
        from app.models.base import Base
        from app.models.tenant import Tenant
        from app.models.user import User

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        Session = async_sessionmaker(engine, expire_on_commit=False)

        async with Session() as seed:
            seed.add_all(
                [
                    Tenant(id=8801, name="S4", code="s4-cache", status="active"),
                    User(
                        id=8801,
                        username="s4_cache_user",
                        email="s4-cache@test.com",
                        email_hash=compute_blind_index("s4-cache@test.com", "email"),
                        password_hash="x",
                        role="user",
                        status="active",
                        tenant_id=8801,
                    ),
                ]
            )
            await seed.commit()

        statements: list[str] = []

        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def _capture(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
            statements.append(statement)

        async with Session() as db:
            token = create_access_token(
                {"sub": "8801", "role": "user", "tenant_id": 8801}
            )
            with patch(
                "app.core.token_blocklist.is_token_revoked",
                new=AsyncMock(return_value=False),
            ):
                user = await get_current_user(
                    request=_http_request(), token=token, db=db
                )

        selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
        assert user.id == 8801
        assert len(selects) == 1, f"认证链路应只发 1 条查询，实际 {len(selects)} 条"
        assert "LEFT OUTER JOIN tenants" in " ".join(selects[0].split())


class TestCanaryDecisionCache:
    """S4：决定路由时复用短 TTL 读缓存，写操作失效缓存。"""

    async def test_cache_hit_skips_query_and_invalidate_refetches(self) -> None:
        from app.models.monitoring import CanaryRecord, CanaryStatus
        from app.services.canary_manager import CanaryManager

        record = CanaryRecord(
            id=1,
            version="v-s4-cache",
            traffic_percent=100,
            status=CanaryStatus.RUNNING,
            started_at=datetime.now(timezone.utc).replace(tzinfo=None),
            auto_rollback_thresholds={},
        )

        class _Scalars:
            def first(self):
                return record

        class _Result:
            def scalars(self):
                return _Scalars()

        class _FakeSession:
            calls = 0

            async def execute(self, stmt):  # noqa: ANN001
                _FakeSession.calls += 1
                return _Result()

        manager = CanaryManager()
        session = _FakeSession()

        first = await manager.decide_version(session, 1, "stable")
        second = await manager.decide_version(session, 1, "stable")
        assert first.use_canary and second.use_canary
        assert _FakeSession.calls == 1, "第二次决策应命中缓存，不再查库"

        hit, decision = manager.try_get_cached_decision(1, "stable")
        assert hit and decision is not None and decision.use_canary

        manager.invalidate_cache()
        assert manager.try_get_cached_decision(1, "stable")[0] is False
        await manager.decide_version(session, 1, "stable")
        assert _FakeSession.calls == 2, "缓存失效后应回源查询"


class TestTrustedProxiesCidr:
    """S5：TRUSTED_PROXIES 支持 CIDR，且仍从右向左取首个非受信 IP。"""

    def test_cidr_proxy_trusted_and_rightmost_untrusted_selected(
        self, monkeypatch
    ) -> None:
        from app.core import rate_limit

        monkeypatch.setattr(
            rate_limit.settings, "trusted_proxies", "172.16.0.0/12,10.0.0.0/8"
        )
        monkeypatch.setattr(
            rate_limit, "get_remote_address", lambda r: "172.18.0.5"
        )
        req = Request(
            {
                "type": "http",
                "client": ("172.18.0.5", 1234),
                "headers": [
                    (
                        b"x-forwarded-for",
                        b"198.51.100.1, 203.0.113.9, 172.18.0.5",
                    )
                ],
            }
        )
        assert rate_limit.get_real_client_ip(req) == "203.0.113.9"

    def test_spoofed_xff_cannot_bypass_via_untrusted_direct_peer(
        self, monkeypatch
    ) -> None:
        from app.core import rate_limit

        monkeypatch.setattr(
            rate_limit.settings, "trusted_proxies", "172.16.0.0/12"
        )
        monkeypatch.setattr(
            rate_limit, "get_remote_address", lambda r: "198.51.100.7"
        )
        req = Request(
            {
                "type": "http",
                "client": ("198.51.100.7", 1234),
                "headers": [(b"x-forwarded-for", b"1.2.3.4")],
            }
        )
        assert rate_limit.get_real_client_ip(req) == "198.51.100.7"


class TestDeploymentProxyValidation:
    """S5：反向代理拓扑下生产环境缺少/写错 TRUSTED_PROXIES 必须拒绝启动。"""

    @staticmethod
    def _production_env(trusted_proxies: str) -> dict[str, str]:
        from cryptography.fernet import Fernet

        return {
            "APP_ENV": "production",
            "DATABASE_URL": "postgresql+asyncpg://u:p@db/db",
            "JWT_SECRET_KEY": "Aa1!" + "x" * 36,
            "JWT_ISSUER": "https://issuer.example.com",
            "JWT_AUDIENCE": "dws-api",
            "MODEL_BERT_REVISION": "a" * 40,
            "PASSWORD_RESET_BASE_URL": "https://example.com/reset-password",
            "PII_ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "ALERTMANAGER_WEBHOOK_SECRET": "webhook-secret-xyz",
            "METRICS_ACCESS_TOKEN": "metrics-secret-xyz",
            "BEHIND_REVERSE_PROXY": "true",
            "TRUSTED_PROXIES": trusted_proxies,
        }

    def test_rejects_empty_trusted_proxies(self) -> None:
        from app.core.config import Settings

        with patch.dict(os.environ, self._production_env(""), clear=False):
            with pytest.raises(ValueError, match="BEHIND_REVERSE_PROXY"):
                Settings()

    def test_rejects_invalid_cidr_entry(self) -> None:
        from app.core.config import Settings

        with patch.dict(
            os.environ, self._production_env("172.16.0.0/12,not-an-ip"), clear=False
        ):
            with pytest.raises(ValueError, match="TRUSTED_PROXIES"):
                Settings()

    def test_accepts_valid_cidr(self) -> None:
        from app.core.config import Settings

        env = self._production_env("172.16.0.0/12,10.0.0.0/8")
        with patch.dict(os.environ, env, clear=False):
            s = Settings()
        assert s.behind_reverse_proxy is True
        assert s.trusted_proxies == "172.16.0.0/12,10.0.0.0/8"


class TestLoginFailureGuard:
    """S5：账号级登录失败计数达到阈值后锁定，成功登录清零。"""

    async def test_lock_and_clear(self, monkeypatch) -> None:
        from app.core import login_guard

        store: dict[str, object] = {}

        async def _fake_get(key: str):
            return store.get(key)

        async def _fake_set(key: str, value, ttl: int = 300, strict: bool = False):
            store[key] = value
            return True

        monkeypatch.setattr(login_guard, "cache_get", _fake_get)
        monkeypatch.setattr(login_guard, "cache_set", _fake_set)
        monkeypatch.setattr(login_guard.settings, "app_env", "production")
        monkeypatch.setattr(login_guard.settings, "login_max_failures", 2)
        monkeypatch.setattr(login_guard.settings, "login_failure_window_seconds", 900)

        # 大小写/首尾空白归一化到同一账号
        assert not await login_guard.is_login_locked(1, "Alice@Example.com")
        await login_guard.record_login_failure(1, "alice@example.com")
        assert not await login_guard.is_login_locked(1, " ALICE@example.com ")
        await login_guard.record_login_failure(1, "alice@example.com")
        assert await login_guard.is_login_locked(1, "alice@example.com")

        # 不同租户互不影响
        assert not await login_guard.is_login_locked(2, "alice@example.com")

        await login_guard.clear_login_failures(1, "alice@example.com")
        assert not await login_guard.is_login_locked(1, "alice@example.com")

    def test_key_does_not_contain_plaintext_identifier(self) -> None:
        from app.core.login_guard import make_login_account_key

        key = make_login_account_key(1, "secret.user@example.com")
        assert "secret" not in key.lower()
        assert "example" not in key.lower()
