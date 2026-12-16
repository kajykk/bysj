"""S5b: 短时签名媒体 URL（HMAC-SHA256）。

私有上传文件在浏览器原生 ``<img>`` / ``<audio>`` 标签中无法携带
``Authorization`` 头。旧方案通过 ``?token=<access_token>`` 放入长期 JWT，
URL 一旦进入日志/历史/Referer 就会泄露可复用凭证。

本模块签发短时、路径绑定的能力 URL：

    /uploads/{owner}/{filename}?expires=...&uid=...&tid=...&role=...&signature=...

- 签名覆盖路径、过期时间与主体（uid/tid/role），任一字段被改即校验失败；
- 密钥由 ``JWT_SECRET_KEY`` 做域分离派生，不直接复用 JWT 签名；
- 默认有效期 300 秒（``MEDIA_URL_TTL_SECONDS``，收敛到 30-3600 秒）；
- ``?token=`` 旧通道仍由 uploads 路由保留，避免破坏既有浏览器链接。
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

from app.core.config import settings
from app.core.contracts import DEFAULT_TENANT_ID, USER_ROLES
from app.core.paths import PUBLIC_DIRS

_SIGNING_PURPOSE = b"dws-media-url-v1"
_SIGNATURE_RE = re.compile(r"^[0-9a-f]{64}$")
_MIN_TTL_SECONDS = 30
_MAX_TTL_SECONDS = 3600


@dataclass(frozen=True, slots=True)
class SignedMediaAccess:
    """通过签名校验后还原出的访问主体信息。"""

    path: str
    expires: int
    user_id: int
    tenant_id: int
    role: str


def _signing_key() -> bytes:
    """从 JWT 密钥派生独立的媒体签名密钥（域分离）。"""
    secret = settings.jwt_secret_key or settings.jwt_private_key_pem
    if not secret:
        raise RuntimeError("MEDIA_URL signing secret unavailable: JWT_SECRET_KEY is empty")
    return hmac.digest(secret.encode("utf-8"), _SIGNING_PURPOSE, "sha256")


def _effective_ttl_seconds(ttl_seconds: int | None) -> int:
    raw = settings.media_url_ttl_seconds if ttl_seconds is None else ttl_seconds
    return max(_MIN_TTL_SECONDS, min(int(raw), _MAX_TTL_SECONDS))


def _validate_sign_target(path: str, user_id: int, tenant_id: int, role: str) -> None:
    if not path.startswith("/uploads/") or any(ch in path for ch in "?#\r\n"):
        raise ValueError("signed media path must be a /uploads/ path without query")
    if user_id < 0:
        raise ValueError("signed media user_id must be non-negative")
    if tenant_id < 1:
        raise ValueError("signed media tenant_id must be positive")
    if role not in USER_ROLES:
        raise ValueError(f"unsupported role for signed media URL: {role}")


def _signature_for(path: str, expires: int, user_id: int, tenant_id: int, role: str) -> str:
    message = f"v1\n{path}\n{expires}\n{user_id}\n{tenant_id}\n{role}".encode("utf-8")
    return hmac.new(_signing_key(), message, hashlib.sha256).hexdigest()


def sign_media_url(
    path: str,
    *,
    user_id: int,
    tenant_id: int | None = None,
    role: str = "user",
    ttl_seconds: int | None = None,
    now: int | None = None,
) -> str:
    """为 ``/uploads/...`` 路径生成短时签名 URL。"""
    uid = int(user_id)
    tid = DEFAULT_TENANT_ID if tenant_id is None else int(tenant_id)
    expires = int(time.time() if now is None else now) + _effective_ttl_seconds(ttl_seconds)
    _validate_sign_target(path, uid, tid, role)
    signature = _signature_for(path, expires, uid, tid, role)
    query = urlencode(
        {
            "expires": expires,
            "uid": uid,
            "tid": tid,
            "role": role,
            "signature": signature,
        }
    )
    return f"{path}?{query}"


def _parse_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def verify_signed_media_url(
    *,
    path: str,
    expires: object,
    uid: object,
    tid: object,
    role: object,
    signature: object,
    now: int | None = None,
) -> SignedMediaAccess | None:
    """校验签名 URL；无效、过期、字段不符或格式错误均返回 ``None``。"""
    if not isinstance(path, str) or not isinstance(role, str):
        return None
    if not isinstance(signature, str) or not _SIGNATURE_RE.match(signature):
        return None
    expires_i = _parse_int(expires)
    uid_i = _parse_int(uid)
    tid_i = _parse_int(tid)
    if expires_i is None or uid_i is None or tid_i is None:
        return None
    try:
        _validate_sign_target(path, uid_i, tid_i, role)
    except ValueError:
        return None

    now_ts = int(time.time() if now is None else now)
    if expires_i <= now_ts:
        return None
    try:
        expected = _signature_for(path, expires_i, uid_i, tid_i, role)
    except RuntimeError:
        return None
    if not hmac.compare_digest(expected, signature):
        return None
    return SignedMediaAccess(
        path=path,
        expires=expires_i,
        user_id=uid_i,
        tenant_id=tid_i,
        role=role,
    )


def maybe_sign_private_media_url(
    url: str | None,
    *,
    user_id: int,
    tenant_id: int | None = None,
    role: str = "user",
    ttl_seconds: int | None = None,
    now: int | None = None,
) -> str | None:
    """仅对 ``/uploads/{数字}/...`` 私有路径签名；公共与外部 URL 原样返回。"""
    if not url or not isinstance(url, str) or not url.startswith("/uploads/"):
        return url
    path = urlsplit(url).path
    segments = path.split("/")
    if len(segments) < 4 or segments[2] in PUBLIC_DIRS or not segments[2].isdigit():
        return url
    return sign_media_url(
        path,
        user_id=user_id,
        tenant_id=tenant_id,
        role=role,
        ttl_seconds=ttl_seconds,
        now=now,
    )


__all__ = [
    "SignedMediaAccess",
    "maybe_sign_private_media_url",
    "sign_media_url",
    "verify_signed_media_url",
]
