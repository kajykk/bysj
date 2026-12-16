"""S5: 账号级登录失败限速（与 slowapi 的 IP 级限流互补）。

背景：
- 现状只有 IP 级限流（生产 5/min，见 api/v1/auth.py::_AUTH_LIMIT）。
  校园网共享出口 NAT 下多个正常用户会互相挤占同一个 IP 桶；同时分布式多 IP
  撞库也缺少账号维度约束。
- 本模块按「租户 + 归一化登录标识」维度记录连续失败次数，达到阈值后暂时
  拒绝该账号的后续登录尝试（返回 429），成功登录后清零。

实现说明：
- 存储走 app.core.cache 的 cache_get/cache_set（Redis 为主、故障时回退内存），
  只存哈希后的账号键与计数，不落原始用户名/邮箱。
- 失败跟踪是尽力而为：缓存异常不阻塞登录主流程（fail-open），与「限流是
  辅助防线」的定位一致；IP 级 slowapi 仍为第一道门。
- 成功登录后写回 0（短 TTL）作为清零。
"""

from __future__ import annotations

import hashlib
import logging

from app.core.cache import cache_get, cache_set
from app.core.config import settings

logger = logging.getLogger(__name__)

_KEY_PREFIX = "login_failures"


def _effective_failure_limit() -> int:
    """生效阈值：开发/测试白名单环境放宽到 >=100，避免测试流程被账号锁干扰。"""
    configured = max(1, int(settings.login_max_failures))
    if settings.dev_credentials_allowed:
        return max(configured, 100)
    return configured


def _effective_window_seconds() -> int:
    return max(60, int(settings.login_failure_window_seconds))


def make_login_account_key(tenant_id: int | None, identifier: str) -> str:
    """构造不可逆账号限速键（不把原始用户名/邮箱写进缓存键）。"""
    normalized = (identifier or "").strip().lower()
    digest = hashlib.sha256(
        f"{tenant_id if tenant_id is not None else 1}:{normalized}".encode("utf-8")
    ).hexdigest()[:32]
    return f"{_KEY_PREFIX}:{digest}"


async def _read_failure_count(key: str) -> int:
    try:
        raw = await cache_get(key)
    except Exception as exc:  # noqa: BLE001
        logger.debug("login_guard read failed (fail-open): %s", exc)
        return 0
    try:
        return max(0, int(raw)) if raw is not None else 0
    except (TypeError, ValueError):
        return 0


async def is_login_locked(tenant_id: int | None, identifier: str) -> bool:
    """当前账号是否已达到失败阈值（被暂时拒绝登录）。"""
    key = make_login_account_key(tenant_id, identifier)
    return await _read_failure_count(key) >= _effective_failure_limit()


async def record_login_failure(tenant_id: int | None, identifier: str) -> int:
    """记录一次登录失败，返回累计失败次数（缓存异常时返回 0，不阻塞主流程）。"""
    key = make_login_account_key(tenant_id, identifier)
    count = await _read_failure_count(key) + 1
    try:
        await cache_set(key, count, ttl=_effective_window_seconds())
    except Exception as exc:  # noqa: BLE001
        logger.debug("login_guard write failed (fail-open): %s", exc)
        return 0
    return count


async def clear_login_failures(tenant_id: int | None, identifier: str) -> None:
    """登录成功后清零该账号的失败计数。"""
    key = make_login_account_key(tenant_id, identifier)
    try:
        await cache_set(key, 0, ttl=1)
    except Exception as exc:  # noqa: BLE001
        logger.debug("login_guard clear failed: %s", exc)
