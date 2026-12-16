"""S5b 回归测试：私有媒体短时签名 URL。

覆盖：
- 签名/校验往返、篡改字段/过期/格式异常拒绝；
- 公共资源与外部 URL 不被签名；
- 日志脱敏会遮蔽 signature 查询参数；
- /uploads 私有文件可凭签名 URL 无 Authorization 访问；
- 上传接口响应返回短时签名 URL 且可直接用于下载。
"""

from __future__ import annotations

import io
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.core.log_sanitizer import sanitize_text
from app.core.media_signing import (
    maybe_sign_private_media_url,
    sign_media_url,
    verify_signed_media_url,
)


def _query(url: str) -> dict[str, str]:
    parsed = urlsplit(url)
    return {key: values[0] for key, values in parse_qs(parsed.query).items()}


class TestSignedMediaToken:
    """签名生成与校验纯函数测试。"""

    def test_sign_and_verify_roundtrip(self) -> None:
        now = 1_800_000_000
        url = sign_media_url(
            "/uploads/1/abc123.jpg",
            user_id=7,
            tenant_id=3,
            role="counselor",
            ttl_seconds=120,
            now=now,
        )
        parsed = urlsplit(url)
        query = _query(url)
        assert parsed.path == "/uploads/1/abc123.jpg"
        assert query["expires"] == str(now + 120)
        assert query["uid"] == "7"
        assert query["tid"] == "3"
        assert query["role"] == "counselor"
        assert len(query["signature"]) == 64
        assert "token=" not in url

        access = verify_signed_media_url(
            path=parsed.path,
            expires=query["expires"],
            uid=query["uid"],
            tid=query["tid"],
            role=query["role"],
            signature=query["signature"],
            now=now + 1,
        )
        assert access is not None
        assert access.user_id == 7
        assert access.tenant_id == 3
        assert access.role == "counselor"
        assert access.path == "/uploads/1/abc123.jpg"

    def test_rejects_tampered_fields(self) -> None:
        now = 1_800_000_000
        base = "/uploads/1/abc123.jpg"
        raw = sign_media_url(
            base,
            user_id=7,
            tenant_id=3,
            role="user",
            ttl_seconds=120,
            now=now,
        )
        parsed = urlsplit(raw)
        query = _query(raw)

        def _verify(**overrides):
            values = {
                "path": parsed.path,
                "expires": query["expires"],
                "uid": query["uid"],
                "tid": query["tid"],
                "role": query["role"],
                "signature": query["signature"],
                "now": now + 1,
            }
            values.update(overrides)
            return verify_signed_media_url(**values)

        assert _verify() is not None
        assert _verify(path="/uploads/2/abc123.jpg") is None
        assert _verify(expires=str(int(query["expires"]) + 1)) is None
        assert _verify(uid="8") is None
        assert _verify(tid="4") is None
        assert _verify(role="admin") is None
        tampered_sig = ("0" if query["signature"][0] != "0" else "1") + query["signature"][1:]
        assert _verify(signature=tampered_sig) is None

    def test_rejects_expired_and_malformed(self) -> None:
        now = 1_800_000_000
        raw = sign_media_url(
            "/uploads/1/abc123.jpg",
            user_id=1,
            tenant_id=1,
            role="user",
            ttl_seconds=60,
            now=now,
        )
        parsed = urlsplit(raw)
        query = _query(raw)
        assert (
            verify_signed_media_url(
                path=parsed.path,
                expires=query["expires"],
                uid=query["uid"],
                tid=query["tid"],
                role=query["role"],
                signature=query["signature"],
                now=now + 60,
            )
            is None
        )
        assert (
            verify_signed_media_url(
                path=parsed.path,
                expires=query["expires"],
                uid=query["uid"],
                tid=query["tid"],
                role="intruder",
                signature=query["signature"],
                now=now + 1,
            )
            is None
        )
        assert (
            verify_signed_media_url(
                path=parsed.path,
                expires="not-an-int",
                uid=query["uid"],
                tid=query["tid"],
                role=query["role"],
                signature=query["signature"],
                now=now + 1,
            )
            is None
        )
        assert (
            verify_signed_media_url(
                path=parsed.path,
                expires=query["expires"],
                uid=query["uid"],
                tid=query["tid"],
                role=query["role"],
                signature="short",
                now=now + 1,
            )
            is None
        )

    def test_ttl_is_bounded(self) -> None:
        now = 1_800_000_000
        expires = int(
            _query(
                sign_media_url(
                    "/uploads/1/abc123.jpg",
                    user_id=1,
                    role="user",
                    ttl_seconds=999_999,
                    now=now,
                )
            )["expires"]
        )
        assert now + 30 <= expires <= now + 3600

    def test_public_and_external_urls_are_not_signed(self) -> None:
        assert (
            maybe_sign_private_media_url("/uploads/audio/mindfulness.mp3", user_id=1)
            == "/uploads/audio/mindfulness.mp3"
        )
        assert (
            maybe_sign_private_media_url("https://example.com/uploads/1/a.jpg", user_id=1)
            == "https://example.com/uploads/1/a.jpg"
        )
        signed = maybe_sign_private_media_url("/uploads/1/a.jpg?foo=1", user_id=1, tenant_id=1, role="user")
        assert signed is not None
        assert "signature=" in signed
        assert "foo=1" not in signed

    def test_log_sanitizer_masks_signature(self) -> None:
        signature = "a" * 64
        sanitized = sanitize_text(f"GET /uploads/1/a.jpg?expires=123&uid=1&signature={signature} HTTP/1.1")
        assert signature not in sanitized
        assert "***MASKED***" in sanitized


@pytest.fixture
def signed_upload_dir(tmp_path: Path, monkeypatch):
    upload_dir = tmp_path / "uploads"
    (upload_dir / "1").mkdir(parents=True)
    (upload_dir / "1" / "abc123.jpg").write_bytes(b"signed-content")

    from app.api.v1 import uploads as uploads_mod
    from app.api.v1 import user_upload as user_upload_mod

    monkeypatch.setattr(uploads_mod, "_resolve_upload_dir", lambda: upload_dir)
    monkeypatch.setattr(user_upload_mod, "_resolve_upload_dir", lambda: upload_dir)
    return upload_dir


class TestSignedMediaRoute:
    """S5b：/uploads 路由对签名 URL 的端到端校验。"""

    def test_signed_url_grants_private_file_access_without_bearer(
        self,
        client: TestClient,
        signed_upload_dir: Path,
        seeded_user_id: int,
    ) -> None:
        url = sign_media_url(
            "/uploads/1/abc123.jpg",
            user_id=seeded_user_id,
            tenant_id=1,
            role="user",
        )
        resp = client.get(url)
        assert resp.status_code == 200
        assert resp.content == b"signed-content"

    def test_expired_and_tampered_signed_url_return_401(
        self,
        client: TestClient,
        signed_upload_dir: Path,
        seeded_user_id: int,
    ) -> None:
        expired = sign_media_url(
            "/uploads/1/abc123.jpg",
            user_id=seeded_user_id,
            tenant_id=1,
            role="user",
            now=int(time.time()) - 3600,
        )
        assert client.get(expired).status_code == 401

        valid = sign_media_url(
            "/uploads/1/abc123.jpg",
            user_id=seeded_user_id,
            tenant_id=1,
            role="user",
        )
        query = _query(valid)
        sig = query["signature"]
        broken_sig = ("0" if sig[0] != "0" else "1") + sig[1:]
        tampered = valid.replace(sig, broken_sig)
        assert client.get(tampered).status_code == 401

        # 缺少 signature 时，即使带 expires/uid/tid/role 也不能放行
        parsed = urlsplit(valid)
        no_sig = f"{parsed.path}?expires={query['expires']}&uid={query['uid']}&tid={query['tid']}&role={query['role']}"
        assert client.get(no_sig).status_code == 401

    def test_upload_response_returns_usable_signed_url(
        self,
        client: TestClient,
        signed_upload_dir: Path,
        seeded_user_id: int,
        as_role,
        auth_headers: dict,
    ) -> None:
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (1, 1), color=(255, 0, 0)).save(buf, format="JPEG")
        buf.seek(0)

        as_role("user", user_id=seeded_user_id)
        resp = client.post(
            "/api/v1/user/upload",
            headers=auth_headers,
            files={"file": ("signed.jpg", buf, "image/jpeg")},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        url = data["url"]
        assert url.startswith(f"/uploads/{seeded_user_id}/")
        assert "signature=" in url
        assert "token=" not in url
        query = _query(url)
        assert {"expires", "uid", "tid", "role", "signature"} <= set(query)
        assert query["uid"] == str(seeded_user_id)

        download = client.get(url)
        assert download.status_code == 200
        assert download.content
