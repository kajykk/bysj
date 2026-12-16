"""SEC-P0-001 修复：/uploads/* 鉴权路由

替代原先的 ``app.mount("/uploads", StaticFiles(...))`` 直接挂载。
原实现任何未登录用户均可访问 ``/uploads/{user_id}/{filename}``，
泄露用户头像、音频、PDF 报告等敏感数据。

本模块用单一路由 ``GET /uploads/{owner}/{filename:path}`` 智能分发：
- ``owner`` 为纯数字 → 用户私有文件，需 JWT 鉴权 + 归属校验
- ``owner`` 在 ``PUBLIC_DIRS`` 白名单 (audio/content) → 公共资源，无需鉴权
- 其他 → 404 (不暴露存在性)

兼容性：保留旧路径 ``/uploads/audio/mindfulness_10min.mp3`` 作为公共资源，
避免破坏已发布到数据库的 ``EducationContent.audio_url`` 记录。

注意：``<audio src="...">`` / ``<img src="...">`` 等浏览器原生标签
无法携带 Authorization header，私有文件路由支持两种 query 鉴权：
1. S5b 短时签名 URL（推荐）：``?expires=...&uid=...&tid=...&role=...&signature=...``，
   由上传接口签发、路径绑定、默认 5 分钟过期，不暴露长期 JWT；
2. ``?token=`` 旧通道（向后兼容，保留给历史链接与旧客户端）。
生产环境配合 HTTPS 与日志脱敏 (SEC-P2-007) 使用。
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi import Path as FastPath
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.contracts import (
    DEFAULT_TENANT_ID,
    USER_ROLE_ADMIN,
    USER_ROLE_COUNSELOR,
    USER_ROLE_SUPER_ADMIN,
    USER_ROLE_USER,
)
from app.core.database import get_db
from app.core.deps import get_current_user, oauth2_scheme
from app.core.media_signing import verify_signed_media_url
from app.core.paths import PUBLIC_DIRS, resolve_upload_dir
from app.core.states import BindingStatus
from app.models.user import User, UserCounselorBinding

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/uploads", tags=["uploads"], include_in_schema=False)

# ARCH-FIX-2026-10-05: 公共资源白名单目录已下沉到 app/core/paths.py。
# 此处保留 PUBLIC_DIRS 名字是为了兼容既有导入方与测试的 patch 路径。

# 安全的文件名模式：禁止路径分隔符、null 字节、点号开头的隐藏文件
# 允许 UUID.ext / uuid.ext / name-1.ext 等常见格式
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9_\-]+\.[A-Za-z0-9]{1,8}$")

# 安全的 user_id 模式：纯数字
_SAFE_USERID_RE = re.compile(r"^\d+$")


# ARCH-FIX-2026-10-05: 原实现硬编码「相对本文件的路径推导」，并因此让
# tasks/scheduler.py 的定时清理任务反向 import 本 HTTP 模块（tasks → api
# 跨层反向依赖）。现委托 app/core/paths.py，Celery worker 不再依赖 FastAPI
# router 的导入链。保留下划线别名是因为既有代码（含 tests）按此名引用。
_resolve_upload_dir = resolve_upload_dir


def _safe_join(base: Path, *parts: str) -> Path:
    """安全地拼接路径并校验仍在 base 内，防止路径遍历。

    - 拒绝 null 字节、``..`` 路径段、绝对路径
    - 解析后必须位于 base 之内
    """
    base_resolved = base.resolve()
    for part in parts:
        if "\x00" in part:
            raise HTTPException(status_code=400, detail="非法的文件路径")
        # 拒绝 .. 路径段
        for segment in part.replace("\\", "/").split("/"):
            if segment == "..":
                raise HTTPException(status_code=400, detail="非法的文件路径")
    candidate = base.joinpath(*parts).resolve()
    if candidate != base_resolved and base_resolved not in candidate.parents:
        raise HTTPException(status_code=400, detail="非法的文件路径")
    return candidate


def _secure_file_response(path: Path) -> FileResponse:
    """以统一的加固响应头直出文件（公共与私有两条出口共用）。

    AUDIT-2026-10-13 (P1-20)：为上传文件补安全响应头。

    ⚠️ **这里刻意偏离审查报告的建议**（报告原话「加 ``Content-Disposition:
    attachment`` + ``nosniff``」）。理由有实测依据，不是保守：
    本模块头注释（本文档 15-18 行）明确写着 ``<audio src>`` / ``<img src>``
    等浏览器原生标签无法携带 Authorization header，端点因此额外支持
    ``?token=`` —— 也就是说**内联渲染是被有意支持的用法**，公共资源
    ``/uploads/audio/mindfulness_10min.mp3`` 正是靠它播放。若强制
    ``attachment``，正念音频与头像预览会全部变成下载，属于功能回归。

    改成两条不破坏内联渲染的头：
    - ``X-Content-Type-Options: nosniff``：禁止浏览器 MIME 嗅探，杜绝
      「Content-Type 是 image/* 但内容其实是 HTML」被嗅探后执行。
    - ``Content-Security-Policy: default-src 'none'; sandbox``：即便用户
      直接导航到该 URL、且上传的是 ``.html``/``.svg``（文件名白名单
      ``_SAFE_FILENAME_RE`` 允许这两种扩展名），脚本也不会在本源执行。
      对 ``<img>``/``<audio>`` 内联加载无副作用（CSP 只作用于被导航的文档）。
    """
    return FileResponse(
        str(path),
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


async def _optional_resolve_user(
    request: Request,
    token: Annotated[str | None, Depends(oauth2_scheme)] = None,
    query_token: Annotated[
        str | None,
        Query(alias="token", description="备用：浏览器原生标签无法带 header 时使用"),
    ] = None,
    db: Annotated[AsyncSession, Depends(get_db)] = None,
) -> User | None:
    """可选鉴权：返回 User 或 None，不抛 401。

    用于 ``serve_upload`` 统一路由——公共资源路径不需要 user，
    私有文件路径在函数体内手动检查 ``user is None`` → 401。

    支持两种 token 传入方式：
    1. Authorization: Bearer <token> (标准方式)
    2. ?token=<token> (浏览器原生标签 fallback)

    如果 token 无效或过期，返回 None（让调用方决定如何处理）。

    实现细节：优先检查 ``app.dependency_overrides[get_current_user]`` (测试用),
    否则调用真实 ``get_current_user`` (生产用), 与 deps._resolve_current_user 一致.

    治理循环依赖: 原实现 ``from app.main import app`` 会形成
    ``api.v1.uploads -> main -> api.v1.uploads`` 启动期循环依赖 (已用 lazy import
    缓解为运行期循环). 改用 ``request.app`` 拿当前 FastAPI 实例 —— FastAPI 在
    路由分发时自动注入 ``request.app``, 语义等价且彻底消除对 app.main 的导入依赖.
    """
    effective_token = token or query_token
    if not effective_token:
        return None

    # 优先走 dependency_overrides (测试 fixture 会注入 mock)
    override = request.app.dependency_overrides.get(get_current_user)
    try:
        if override is not None:
            import inspect

            result = override(request=request, token=effective_token, db=db)
            if inspect.isawaitable(result):
                return await result
            return result
        return await get_current_user(request=request, token=effective_token, db=db)
    except HTTPException:
        # 鉴权失败不在此处抛出，由调用方根据场景决定
        return None


@router.get(
    "/{owner}/{filename:path}",
    responses={
        200: {"description": "文件内容"},
        400: {"description": "非法路径"},
        401: {"description": "未认证"},
        403: {"description": "无权访问他人文件"},
        404: {"description": "文件不存在"},
    },
)
async def serve_upload(
    request: Request,
    owner: Annotated[
        str, FastPath(description="用户 ID（数字）或公共目录名（audio/content）")
    ],
    filename: Annotated[str, FastPath(description="文件相对路径")],
    current_user: Annotated[User | None, Depends(_optional_resolve_user)] = None,
    db: Annotated[AsyncSession, Depends(get_db)] = None,
    expires: Annotated[int | None, Query(description="短时签名过期时间 (Unix 秒)")] = None,
    uid: Annotated[int | None, Query(description="短时签名主体用户 ID")] = None,
    tid: Annotated[int | None, Query(description="短时签名租户 ID")] = None,
    role: Annotated[str | None, Query(description="短时签名主体角色")] = None,
    signature: Annotated[str | None, Query(description="短时签名 (HMAC-SHA256)")] = None,
) -> FileResponse:
    """统一处理 /uploads/* 请求，根据 owner 类型分发。

    **公共资源** (owner in ``PUBLIC_DIRS``，如 ``audio``/``content``)：
    - 无需鉴权（教育内容音频等）
    - filename 可包含子路径，如 ``mindfulness_10min.mp3``

    **用户私有文件** (owner 为纯数字)：
    - 必须鉴权 (Authorization header、``?token=`` 旧参数或 S5b 短时签名 URL)
    - ``user`` 角色：只能访问 ``owner == current_user.id`` 的文件
    - ``counselor`` 角色：只能访问**与自己存在有效绑定**的用户的文件
      （AUDIT-2026-10-08 P1-5 修复：此前可访问任意用户文件）
    - ``admin``/``super_admin`` 角色：可访问任意用户文件（平台管理职责）
    - filename 必须匹配 ``^[A-Za-z0-9_\\-]+\\.[A-Za-z0-9]{1,8}$`` (UUID.ext)
    """
    if not owner or not filename:
        raise HTTPException(status_code=404, detail="文件不存在")

    base = _resolve_upload_dir()

    # 分支 1：公共资源
    if owner in PUBLIC_DIRS:
        # filename 允许含子路径（如 audio/sub/file.mp3），但 owner 已固定
        # 拼接路径：uploads/audio/<filename>
        try:
            full_path = _safe_join(base, owner, filename)
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning(
                "public_upload.path_resolve.failed owner=%s filename=%s err=%s",
                owner,
                filename,
                exc,
            )
            raise HTTPException(status_code=400, detail="非法的文件路径") from exc

        if not full_path.is_file():
            raise HTTPException(status_code=404, detail="文件不存在")
        return _secure_file_response(full_path)

    # 分支 2：用户私有文件
    if not _SAFE_USERID_RE.match(owner):
        # owner 既不在公共白名单，也不是数字 → 404 (不暴露存在性)
        raise HTTPException(status_code=404, detail="文件不存在")

    user_id = int(owner)

    # 鉴权：优先 Authorization / 旧 ?token=；无有效用户时校验 S5b 短时签名。
    # 签名 URL 是路径绑定的能力凭证，校验通过后无需再做角色/绑定/租户分支。
    signed_access = None
    if current_user is None:
        signed_access = verify_signed_media_url(
            path=f"/uploads/{owner}/{filename}",
            expires=expires,
            uid=uid,
            tid=tid,
            role=role,
            signature=signature,
        )
        if signed_access is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="未提供认证Token",
            )

    # 归属校验
    if current_user is not None and current_user.role == USER_ROLE_USER and current_user.id != user_id:
        # 不暴露存在性，统一返回 404
        raise HTTPException(status_code=404, detail="文件不存在")
    # AUDIT-2026-10-01 (P1-2) 修复：原白名单 ("user", "counselor", "admin") 遗漏
    # super_admin，导致平台管理员（最高权限角色）读取任意私有文件被 403。
    # 改为引用 app.core.contracts 的角色常量：字面量散落正是本次漏项的原因。
    if current_user is not None and current_user.role not in (
        USER_ROLE_USER,
        USER_ROLE_COUNSELOR,
        USER_ROLE_ADMIN,
        USER_ROLE_SUPER_ADMIN,
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="权限不足")

    # AUDIT-2026-10-08 (P1-5)：``counselor`` 此前只要角色对就能读**任意**用户的
    # 私有文件，等于任意咨询师拿到一个 user_id 就能遍历全校师生的心理健康评估
    # 音频/报告（文件名是 UUID，但 user_id 是连续整数，极易枚举）。
    # 收紧为「仅限已建立有效咨询绑定的用户」，与
    # ``CounselorService.get_user_detail`` 的绑定校验同源同口径。
    #
    # 租户隔离：绑定两端都必须在同一租户。REV-2026-10-20 (S3) 之前，绑定接口
    # 只校验角色/状态、不比对 tenant_id，所以"跨租户绑定在接口层已被拒绝"的
    # 前提并不成立；现在绑定接口与详情接口都已补上租户校验（双层）：
    # 1) BindingMixin.bind_by_code 拒绝跨租户绑定；
    # 2) 本端点对 counselor 走绑定校验、对 admin 走下方租户比对。
    if current_user is not None and current_user.role == USER_ROLE_COUNSELOR and current_user.id != user_id:
        # db 为 None 说明该端点被以无 DB 依赖的方式调用（仅测试构造签名），
        # 此时无法验证绑定 —— 对 counselor 而言这是fail-closed 的正确方向。
        if db is None:
            raise HTTPException(status_code=404, detail="文件不存在")
        binding_stmt = select(UserCounselorBinding).where(
            UserCounselorBinding.counselor_id == current_user.id,
            UserCounselorBinding.user_id == user_id,
            UserCounselorBinding.status == BindingStatus.ACTIVE,
        )
        bound = (await db.execute(binding_stmt)).scalar_one_or_none()
        if bound is None:
            # 统一 404：不区分「无绑定」与「文件不存在」，避免探测绑定关系
            raise HTTPException(status_code=404, detail="文件不存在")

    # REV-2026-10-20 (S3)：admin 分支补租户比对。
    # 原实现 admin 直接放行到 ``_secure_file_response`` —— 租户 B 的 admin
    # 知道 user_id 与文件名即可下载他租户的量表/音频（文件名是 UUID，故列为
    # 中等而非严重，但口径缺口与 ``tenant_export.py`` 的写法不一致）。
    # super_admin 是平台角色（require_platform_admin 语义），跨租户读取是其
    # 设计用途，不在此收紧。
    if current_user is not None and current_user.role == USER_ROLE_ADMIN and current_user.id != user_id:
        if db is None:
            # 与 counselor 分支同向 fail-closed：无 DB 无法验租户 ⇒ 不暴露存在性
            raise HTTPException(status_code=404, detail="文件不存在")
        target_tenant = (
            await db.execute(select(User.tenant_id).where(User.id == user_id))
        ).scalar_one_or_none()
        if (target_tenant or DEFAULT_TENANT_ID) != (
            current_user.tenant_id or DEFAULT_TENANT_ID
        ):
            logger.warning(
                "private_upload.cross_tenant_blocked admin_id=%s admin_tenant=%s "
                "target_user=%s target_tenant=%s",
                current_user.id,
                current_user.tenant_id,
                user_id,
                target_tenant,
            )
            raise HTTPException(status_code=404, detail="文件不存在")

    # filename 安全校验：私有文件的 filename 必须是单段 UUID.ext
    # 取最后一段（防止用户传入 a/b/c.jpg）
    filename_last = filename.rsplit("/", 1)[-1]
    if not _SAFE_FILENAME_RE.match(filename_last):
        raise HTTPException(status_code=400, detail="非法的文件名")

    try:
        full_path = _safe_join(base, str(user_id), filename_last)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(
            "private_upload.path_resolve.failed user_id=%s filename=%s err=%s",
            user_id,
            filename,
            exc,
        )
        raise HTTPException(status_code=400, detail="非法的文件路径") from exc

    if not full_path.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")

    # 二次校验：确保解析后的路径在 uploads/{user_id}/ 下
    expected_dir = (base / str(user_id)).resolve()
    if expected_dir not in full_path.parents:
        raise HTTPException(status_code=400, detail="非法的文件路径")

    # P2-33 第二批：改调统一审计 helper SSOT（ip 由 helper 从 request 取）。
    # S5b：签名访问的 actor 来自已验签的 uid/tid/role，保证审计归属仍然准确。
    if current_user is not None:
        audit_actor_id = current_user.id
        audit_actor_role = current_user.role
        audit_tenant_id = current_user.tenant_id
        access_method = "token_or_header"
    else:
        if signed_access is None:  # pragma: no cover - 上游已拦截
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="未提供认证Token",
            )
        audit_actor_id = signed_access.user_id
        audit_actor_role = signed_access.role
        audit_tenant_id = signed_access.tenant_id
        access_method = "signed_url"

    await record_audit(
        db,
        actor_id=audit_actor_id,
        actor_role=audit_actor_role,
        action="user_file_download",
        target_type="user_upload",
        target_id=user_id,
        detail={
            "owner": owner,
            "filename": filename_last,
            "accessor_role": audit_actor_role,
            "self_access": audit_actor_id == user_id,
            "access_method": access_method,
        },
        request=request,
        tenant_id=audit_tenant_id,
    )
    await db.commit()

    return _secure_file_response(full_path)


__all__ = ["router", "PUBLIC_DIRS"]
