from __future__ import annotations

import inspect as _inspect
import ipaddress
import logging
import typing as _typing
from functools import lru_cache

from fastapi import Request, Response
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import settings

logger = logging.getLogger(__name__)


@lru_cache(maxsize=8)
def _parse_trusted_proxies(
    raw: str | None,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """解析受信代理 IP / CIDR 集合（S5：支持网段，适配容器动态 IP）。

    支持单 IP（视为 /32 或 /128）与 CIDR（如 172.16.0.0/12）。非法条目忽略并
    记录 warning（不静默伪装成受信）。
    OPT-P2-001：以配置原文作为缓存键（maxsize=8 覆盖运行期变更），
    避免 key_func 在每个请求上重复执行解析。
    """
    if not raw:
        return ()
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in raw.split(","):
        token = entry.strip()
        if not token:
            continue
        try:
            networks.append(ipaddress.ip_network(token, strict=False))
        except ValueError:
            logger.warning("TRUSTED_PROXIES 忽略非法条目: %r", token)
    return tuple(networks)


def _get_trusted_proxy_set() -> tuple[
    ipaddress.IPv4Network | ipaddress.IPv6Network, ...
]:
    raw = settings.trusted_proxies
    return _parse_trusted_proxies(raw or None)


def _ip_matches_trusted(
    ip: str,
    trusted_proxies: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> bool:
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return False
    return any(
        net.version == addr.version and addr in net for net in trusted_proxies
    )


def get_real_client_ip(request: Request) -> str:
    """获取真实客户端 IP。

    M5 修复：在反向代理（Nginx/ALB）后部署时，``request.client.host`` 始终是代理 IP，
    所有用户共享同一个限流桶，导致限流失效。本函数解析 ``X-Forwarded-For`` 头获取真实 IP。

    P0-S2 修复：原实现直接信任 X-Forwarded-For 头的第一个 IP，攻击者可伪造该头
    每次使用不同 IP 绕过限流。现在仅当直接连接来自受信代理（TRUSTED_PROXIES 配置）
    时才解析 X-Forwarded-For，否则使用直接连接 IP。

    安全说明：
    - 从右向左遍历 X-Forwarded-For，跳过所有受信代理 IP，取第一个非受信 IP 作为真实客户端 IP
    - 仅受信代理的请求才会解析 X-Forwarded-For，防止客户端伪造
    - 若未配置受信代理或头不存在，回退到 ``request.client.host``
    - 生产环境应配置 TRUSTED_PROXIES 为 nginx/ALB 的 IP 或 CIDR（推荐私网网段）
    """
    direct_ip = get_remote_address(request)
    trusted_proxies = _get_trusted_proxy_set()

    # 仅当直接连接来自受信代理时，才信任 X-Forwarded-For 头
    if trusted_proxies and _ip_matches_trusted(direct_ip, trusted_proxies):
        forwarded_for = request.headers.get("x-forwarded-for", "")
        if forwarded_for:
            # X-Forwarded-For 格式: "client_ip, proxy1, proxy2" (左侧最原始，右侧最近一跳)
            # H-Core-4 修复：从右向左遍历，跳过所有受信代理 IP，第一个非受信代理 IP 才是真实客户端 IP。
            # 防止攻击者通过受信代理发送 "X-Forwarded-For: fake_ip, real_ip"
            # 使 split(",")[0] 返回 fake_ip 绕过限流。
            ips = [ip.strip() for ip in forwarded_for.split(",") if ip.strip()]
            if ips:
                for ip in reversed(ips):
                    if not _ip_matches_trusted(ip, trusted_proxies):
                        return ip
                # 全部都是受信代理 IP (罕见)，回退到最左侧 IP
                return ips[0]
    # 未配置受信代理或非受信代理请求时，使用直接连接 IP
    return direct_ip


def _redact_redis_url(url: str) -> str:
    """REVIEW-2026-11-06 (M-04)：日志只记 host/port/db，password 打码。

    生产 REDIS_URL 常形如 ``redis://:password@host:6379/0``，且同一后端
    承载 token blocklist 与密码重置码；明文写进 info/critical 日志等于把
    凭据交给任何可读日志者。
    """
    try:
        from urllib.parse import urlsplit, urlunsplit

        parts = urlsplit(url)
        if not parts.password:
            return url
        host = parts.hostname or ""
        if parts.port:
            host = f"{host}:{parts.port}"
        userinfo = f"{parts.username or ''}:***@"
        return urlunsplit(
            (parts.scheme, userinfo + host, parts.path, parts.query, parts.fragment)
        )
    except ValueError:
        return "<redis-url-redacted>"


def _build_limiter() -> Limiter:
    app_env = settings.app_env.lower()
    kwargs: dict = {}

    if app_env == "production":
        redis_url = settings.redis_url
        if redis_url and redis_url.startswith("redis"):
            kwargs["storage_uri"] = redis_url
            logger.info("Rate limiter using Redis backend: %s", _redact_redis_url(redis_url))
        else:
            logger.warning(
                "PRODUCTION environment but REDIS_URL not properly configured. "
                "Rate limiter will use in-memory storage (state lost on restart)."
            )

    # v1.27 安全加固: 开发/测试环境也启用限流（更宽松），以便发现集成问题
    # 生产环境: 60/minute
    # 开发/测试环境: 600/minute（仅用于本地开发，不影响生产行为）
    if app_env == "production":
        default_limits = ["60/minute"]
    else:
        default_limits = ["600/minute"]
        if app_env in ("development", "test"):
            logger.info(
                "Rate limiter enabled in %s mode with relaxed limits (600/min). " "Production uses 60/min.",
                app_env,
            )

    # M5 修复：使用 get_real_client_ip 替代 get_remote_address，
    # 在反向代理后正确识别真实客户端 IP
    limiter = Limiter(key_func=get_real_client_ip, default_limits=default_limits, **kwargs)
    # v1.27: 限流始终启用（不再仅在生产环境），但 dev/test 有更宽松的限制
    limiter.enabled = True
    return limiter


limiter = _build_limiter()


# --- slowapi __globals__ 兼容补丁 ---
# 问题: slowapi 的 @limiter.limit 用 functools.wraps 生成包装函数, 包装函数的
# __globals__ 指向 slowapi.extension 模块而非路由所在模块。当路由模块使用
# ``from __future__ import annotations`` (PEP 563) 时, 注解变为字符串,
# FastAPI 通过 func.__globals__ 解析 ForwardRef 时在 slowapi 命名空间中找不到
# 路由模块的类型 (如 AlertManagerPayload) → PydanticUndefinedAnnotation。
#
# 修复: 在包装函数上设置 __signature__, 其中参数注解已用原函数的 __globals__
# (正确的命名空间) 预解析为实际类型对象。inspect.signature() 优先返回 __signature__,
# FastAPI 的 get_typed_annotation 看到非字符串注解直接返回, 不再需要 __globals__ 解析。
_original_limit = limiter.limit


def _patched_limit(*args, **kwargs):
    original_decorator = _original_limit(*args, **kwargs)

    def decorator(func):
        wrapped = original_decorator(func)
        try:
            globalns = getattr(func, "__globals__", {})
            hints = _typing.get_type_hints(func, globalns, None, include_extras=True)
            sig = _inspect.signature(func)
            new_params = [
                param.replace(annotation=hints[name]) if name in hints else param
                for name, param in sig.parameters.items()
            ]
            return_annotation = hints.get("return", sig.return_annotation)
            wrapped.__signature__ = sig.replace(parameters=new_params, return_annotation=return_annotation)
        except Exception:
            # AUDIT-2026-10-06 (P1-9): 原实现裸 `pass`，注释称「后续会以原错误暴露」
            # 但该路径没有任何记录，后续报错与此处根因脱节。补 debug 日志。
            logger.debug(
                "限流装饰器签名修补失败, 回退原始签名 (func=%s)",
                getattr(func, "__name__", func),
                exc_info=True,
            )
        return wrapped

    return decorator


limiter.limit = _patched_limit


def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> Response:
    from fastapi.responses import JSONResponse

    # STAB-P1-001: 统一响应体为 {code, message, data, error} 结构
    return JSONResponse(
        status_code=429,
        content={
            "code": 429,
            "message": "请求过于频繁，请稍后再试",
            "data": None,
            "error": {
                "code": "RATE_LIMIT_EXCEEDED",
                "message": "请求过于频繁，请稍后再试",
            },
        },
    )


class SafeRateLimitMiddleware:
    """OPT-A1-2：包裹 SlowAPIMiddleware 的安全外壳。

    背景：应用级异常处理器注册在内层 ExceptionMiddleware 上，而
    SlowAPIMiddleware 对 default_limits 的拒绝是在自身 dispatch 中抛出
    ``RateLimitExceeded`` —— 用户中间件层的异常不会被内层异常处理器捕获，
    会一路冒泡到 ServerErrorMiddleware 退化为 500。

    本外壳注册在 SlowAPIMiddleware 外侧，就地捕获并转换为统一的 429 JSON 响应
    （复用 ``rate_limit_exceeded_handler``），同时保留装饰器路径
    （@limiter.limit 在路由内抛出）由 ExceptionMiddleware 正常处理的能力。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        except RateLimitExceeded as exc:
            logger.warning(
                "Rate limit exceeded at middleware layer: %s %s -> 429",
                scope.get("method"),
                scope.get("path"),
            )
            response = rate_limit_exceeded_handler(Request(scope), exc)
            await response(scope, receive, send)


def install_rate_limiter(app) -> None:
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)
    # OPT-A1-2：先注册 SlowAPIMiddleware 再注册外壳（Starlette 后注册者在外层），
    # 确保中间件层的 RateLimitExceeded 被就地捕获而非冒泡为 500
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(SafeRateLimitMiddleware)
    # M-02 修复：生产环境下显式校验 Redis 连通性，避免 slowapi 静默降级到内存存储
    # 导致多实例部署时限流计数相互独立而失效。
    _verify_redis_backend()


def _verify_redis_backend() -> None:
    """生产环境校验 Redis 限流后端连通性；默认 fail-fast，拒绝带残缺防护启动。

    slowapi 在 Redis 不可用时会静默降级到进程内内存存储，多实例部署下
    每个实例独立计数，限流将完全失效（登录爆破防护形同虚设）。

    AUDIT-2026-09-28-P0-6 修复：原实现无论 Redis 是否可达都只记一条 critical 日志
    然后**照常启动**——日志会被淹没，生产上表现为"限流配置看起来都在，实际不生效"。
    现改为：生产环境（且 ``rate_limit_require_redis=True``，默认）下直接抛错阻止启动，
    把故障暴露在部署期。运维如需计划内降级，显式设 ``RATE_LIMIT_REQUIRE_REDIS=false``。

    RES-P3-006: 复用 slowapi limiter 内部的 Redis storage (limits 库),
    避免新建独立的 redis.from_url 客户端。slowapi Limiter 通过 storage_uri
    配置 Redis 后, _storage 属性指向 limits.storage.RedisStorage, 其 check()
    方法会执行真实的 Redis 读写测试 (SET + DEL).

    Raises:
        RuntimeError: 生产环境要求 Redis 后端但不可达或未配置时抛出。
    """
    if settings.app_env.lower() != "production":
        return

    require_redis = getattr(settings, "rate_limit_require_redis", True)
    redis_url = settings.redis_url

    if not redis_url or not redis_url.startswith("redis"):
        msg = (
            "Rate limiter has no Redis backend configured in production. "
            "Multi-instance deployments would have per-instance (ineffective) rate limits. "
            "Set REDIS_URL, or set RATE_LIMIT_REQUIRE_REDIS=false to accept degradation."
        )
        if require_redis:
            logger.critical(msg)
            raise RuntimeError(msg)
        logger.warning(msg)
        return

    # RES-P3-006: 复用 slowapi limiter 内部的 Redis storage, 避免新建客户端
    # _storage 是 slowapi/limits 库的内部属性, 但没有公共 API 暴露 storage 实例
    try:
        storage = getattr(limiter, "_storage", None)
        if storage is not None and storage.check():
            logger.info("Rate limiter Redis backend connectivity verified.")
            return
        # storage 为 None 或 check() 返回 False
        msg = (
            f"Rate limiter Redis backend check returned False. "
            f"slowapi will silently degrade to in-memory storage, causing rate limits "
            f"to be per-instance in multi-instance deployments. "
            f"REDIS_URL={_redact_redis_url(redis_url)}"
        )
        if require_redis:
            logger.critical(msg)
            raise RuntimeError(msg)
        logger.critical(msg)
        return
    except RuntimeError:
        raise
    except Exception as exc:
        msg = (
            f"Rate limiter Redis backend is UNREACHABLE ({exc}). "
            f"slowapi will silently degrade to in-memory storage, causing rate limits "
            f"to be per-instance in multi-instance deployments. "
            f"REDIS_URL={_redact_redis_url(redis_url)}"
        )
        logger.critical(msg)
        if require_redis:
            raise RuntimeError(msg) from exc
