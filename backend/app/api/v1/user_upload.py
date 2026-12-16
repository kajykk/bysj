import asyncio
import html
import logging
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

try:
    import magic
except ImportError as exc:  # pragma: no cover - dependency requirement enforcement
    raise RuntimeError("python-magic is required for upload MIME validation") from exc

# SEC-FIX (H2): 复用 uploads.py 的绝对路径解析, 修复 CWD 依赖——
# 原 Path("uploads") 在非 backend 目录启动时写入与下载/清理任务不同的目录,
# 导致文件 404 且 30 天清理任务无法触及。
from app.api.v1.uploads import _resolve_upload_dir
from app.core.audit import record_audit
from app.core.database import get_db
from app.core.degradation import record_silent_degradation
from app.core.deps import require_permission
from app.core.media_signing import sign_media_url
from app.core.openapi_responses import COMMON_ERROR_RESPONSES
from app.core.rate_limit import limiter
from app.core.response import ok
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.upload import UploadBatchResult, UploadResult
from app.services.file_security_service import process_uploaded_file

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/user/upload", tags=["user-upload"])

ALLOWED_EXTENSIONS: dict[str, set[str]] = {
    "image": {"jpg", "jpeg", "png", "gif", "webp"},
    "audio": {"mp3", "wav", "ogg", "m4a", "aac"},
    "document": {"pdf", "txt", "csv"},
}

# MIME类型映射（用于验证文件内容）
ALLOWED_MIME_TYPES: dict[str, set[str]] = {
    "image": {"image/jpeg", "image/png", "image/gif", "image/webp"},
    "audio": {
        "audio/mpeg",
        "audio/wav",
        "audio/ogg",
        "audio/mp4",
        "audio/aac",
        "audio/x-m4a",
    },
    "document": {"application/pdf", "text/plain", "text/csv", "application/csv"},
}

MAX_FILE_SIZE = 20 * 1024 * 1024
# Content-Length 还包含 multipart boundary、文件名和表单字段，不能直接与
# 文件大小上限比较；预留给协议开销，实际文件大小仍由流式累计精确限制。
_UPLOAD_MULTIPART_OVERHEAD = 1024 * 1024
CHUNK_SIZE = 1024 * 1024

# L-19 修复：定义允许的 category 集合，用于验证用户传入的 category 参数
ALLOWED_CATEGORIES = set(ALLOWED_EXTENSIONS.keys())


def _validate_category(category: str | None) -> str | None:
    """验证 category 是否在允许的列表中。

    如果 category 不为 None 且不在允许列表中，抛出 400 错误。
    """
    if category is not None and category not in ALLOWED_CATEGORIES:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件分类: {category}，允许: {', '.join(sorted(ALLOWED_CATEGORIES))}",
        )
    return category


def _safe_resolve_path(base: Path, user_id: str, save_name: str) -> Path:
    """防御性校验：确保解析后的路径仍在 base 目录内，防止任何形式的路径遍历。"""
    base_resolved = base.resolve()
    candidate = (base / user_id / save_name).resolve()
    if base_resolved != candidate and base_resolved not in candidate.parents:
        raise HTTPException(status_code=400, detail="非法的文件路径")
    return candidate


# P2 并发上限：批量上传改为信号量约束的并行处理（替代串行循环）。
# UploadFile 之间无共享状态，纯 IO 密集（读流 + 落盘 + to_thread 安全扫描），
# 并发 3 在 20MB 上限与 10 文件上限下内存可控；审计日志仍在全部完成后统一写一次。
_BATCH_CONCURRENCY = 3


async def _process_batch_file(
    file: UploadFile,
    category: str | None,
    upload_base: Path,
    user_id_str: str,
    current_user_id: int,
    *,
    tenant_id: int | None = None,
    actor_role: str = "user",
) -> dict:
    """处理批量上传中的单个文件（供 asyncio.gather 并发调用）。"""
    if not file.filename:
        return {"filename": "", "error": "文件名为空", "skipped": True}
    try:
        ext = _validate_extension(file.filename, category)
        file_id = uuid.uuid4().hex[:12]
        save_name = f"{file_id}.{ext}"
        save_path = _safe_resolve_path(upload_base, user_id_str, save_name)
        # L-03 修复：与单文件端点共用统一顺序（先校验 MIME 再落盘 + 安全扫描），
        # 失败清理由 _validate_and_save_upload 的 finally 保证
        size = await _validate_and_save_upload(file, save_path, category)
        # S5b：响应返回短时签名 URL，供浏览器原生标签直接访问；
        # 审计/清理仍使用 canonical 路径（签名参数不落库）。
        url = sign_media_url(
            f"/uploads/{current_user_id}/{save_name}",
            user_id=current_user_id,
            tenant_id=tenant_id,
            role=actor_role,
        )
        return {
            "url": url,
            "filename": save_name,
            "original_name": html.escape(file.filename),
            "size": size,
        }
    except HTTPException as exc:
        return {"filename": file.filename, "error": exc.detail}
    except Exception:
        # 记录错误并继续处理后续文件，不中断整个批量上传
        return {"filename": file.filename, "error": "内部错误"}


def _validate_extension(filename: str, category: str | None = None) -> str:
    if "/" in filename or "\\" in filename or "\x00" in filename:
        raise HTTPException(status_code=400, detail="文件名包含非法字符")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if not ext:
        raise HTTPException(status_code=400, detail="文件缺少扩展名")
    if category and category in ALLOWED_EXTENSIONS:
        if ext not in ALLOWED_EXTENSIONS[category]:
            raise HTTPException(
                status_code=400,
                detail=f"不支持的文件类型: .{ext}，允许: {', '.join(ALLOWED_EXTENSIONS[category])}",
            )
    else:
        all_ext = set()
        for exts in ALLOWED_EXTENSIONS.values():
            all_ext |= exts
        if ext not in all_ext:
            raise HTTPException(status_code=400, detail=f"不支持的文件类型: .{ext}")
    return ext


async def _validate_mime_type(file_content: bytes, category: str | None = None) -> None:
    """验证文件MIME类型与扩展名匹配（使用 python-magic）。"""
    try:
        mime = magic.from_buffer(file_content, mime=True)
    except (magic.MagicException, OSError) as exc:
        # 2026-11（阶段 0）：libmagic 不可用时改为 fail-closed（与 clamav_fail_open=False 同口径）。
        # 旧行为是「跳过 MIME 校验、只留扩展名白名单」并返回成功，调用方无法区分
        # 「已校验」与「未校验」，属于安全校验 fail-open；现改为 503 拒绝上传。
        logger.error("SEC-UPLOAD: libmagic unavailable, reject upload (fail-closed): %s", exc)
        record_silent_degradation("api.user_upload.validate_mime_type")
        raise HTTPException(
            status_code=503,
            detail="文件类型校验服务暂不可用，上传已拒绝，请稍后重试",
        ) from exc

    # 确定允许的MIME类型
    if category and category in ALLOWED_MIME_TYPES:
        allowed = ALLOWED_MIME_TYPES[category]
    else:
        allowed = set()
        for mime_types in ALLOWED_MIME_TYPES.values():
            allowed |= mime_types

    if mime not in allowed:
        raise HTTPException(status_code=400, detail=f"文件内容类型({mime})与扩展名不匹配")


async def _save_upload_stream(file: UploadFile, save_path: Path) -> tuple[int, bytes]:
    """保存上传文件，返回文件大小和文件头部内容（用于MIME验证）。

    修复：只读取文件头部 8KB 用于 MIME 校验，避免将整个文件读入内存。
    原实现将整个文件（最多 20MB）追加到内存，并发上传会导致 OOM。
    python-magic 的 from_buffer 只需前几 KB 即可识别 MIME 类型。

    P1 问题 2 修复：``Path.open`` / ``f.write`` / ``unlink`` 是同步阻塞 IO，
    直接在 async 函数中调用会阻塞事件循环（并发上传时拖慢同 worker 的所有请求）。
    现统一交给 ``run_in_threadpool`` 执行。
    """
    size = 0
    head_bytes = b""
    head_collected = False
    _HEAD_LIMIT = 8192  # magic 只需前几 KB 即可识别 MIME
    with save_path.open("wb") as f:
        while True:
            chunk = await file.read(CHUNK_SIZE)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_FILE_SIZE:
                # 先关闭文件句柄，再删除文件（Windows需要）
                await run_in_threadpool(f.close)
                await run_in_threadpool(save_path.unlink, missing_ok=True)
                raise HTTPException(status_code=400, detail="文件大小超过20MB限制")
            # 同步写盘 → 线程池，避免阻塞事件循环
            await run_in_threadpool(f.write, chunk)
            # 只收集文件头部用于 MIME 校验，避免全量加载
            if not head_collected:
                remaining = _HEAD_LIMIT - len(head_bytes)
                if remaining > 0:
                    head_bytes += chunk[:remaining]
                if len(head_bytes) >= _HEAD_LIMIT:
                    head_collected = True
    await file.seek(0)
    return size, head_bytes


def _reject_oversized_upload(file: UploadFile) -> None:
    """multipart 解析后按实际文件大小尽早拒绝超限项。

    ``Content-Length`` 包含表单边界与字段，不能代替单文件大小；当前
    Starlette 在解析完成后维护 ``UploadFile.size``。旧版本没有该属性时
    返回 None，仍由 ``_save_upload_stream`` 的累计字节数兜底。
    """
    size = getattr(file, "size", None)
    if isinstance(size, int) and not isinstance(size, bool) and size > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="文件大小超过20MB限制")


async def _validate_and_save_upload(
    file: UploadFile,
    save_path: Path,
    category: str | None,
) -> int:
    """单文件/批量端点共用的上传处理顺序（L-03）。

    H-API-8：先读文件头部校验 MIME, 校验通过后才落盘, 避免未校验内容先写入磁盘；
    落盘后再做 EXIF 剥离 + ClamAV 扫描。任一环节失败都会删除已落盘文件，
    保证失败时不残留。

    Returns:
        落盘文件的字节数。
    """
    success = False
    try:
        _reject_oversized_upload(file)
        head_content = await file.read(8192)
        await file.seek(0)
        await _validate_mime_type(head_content, category)
        size, _ = await _save_upload_stream(file, save_path)
        # SEC-P2-003: EXIF 剥离 + ClamAV 病毒扫描（to_thread 避免阻塞事件循环）
        safe, sec_msg = await asyncio.to_thread(
            process_uploaded_file, save_path, category
        )
        if not safe:
            raise HTTPException(status_code=400, detail=f"文件安全检查失败: {sec_msg}")
        success = True
        return size
    finally:
        # unlink(missing_ok=True) 在文件尚未创建时也安全；成功时不清理
        if not success:
            save_path.unlink(missing_ok=True)


@router.post("", response_model=ApiResponse[UploadResult], responses=COMMON_ERROR_RESPONSES)
@limiter.limit("20/minute")
async def upload_file(
    request: Request,
    current_user: Annotated[User, Depends(require_permission("user.settings.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    file: UploadFile = File(...),
    category: str | None = None,
) -> dict:
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名为空")

    # 在读取文件头/调用 libmagic 前拒绝明确超限请求，避免超大文件先落入
    # MIME 服务不可用分支；chunked 请求没有可靠 Content-Length，仍由
    # _save_upload_stream 的累计字节数强制限制。
    content_length = request.headers.get("content-length")
    if (
        content_length
        and content_length.isdigit()
        and int(content_length) > MAX_FILE_SIZE + _UPLOAD_MULTIPART_OVERHEAD
    ):
        raise HTTPException(status_code=400, detail="文件大小超过20MB限制")

    # L-19 修复：验证 category 参数，避免传入未知 category 跳过扩展名检查
    category = _validate_category(category)
    ext = _validate_extension(file.filename, category)

    upload_base = _resolve_upload_dir()
    upload_base.mkdir(parents=True, exist_ok=True)
    user_id_str = str(current_user.id)
    user_dir = upload_base / user_id_str
    user_dir.mkdir(parents=True, exist_ok=True)

    file_id = uuid.uuid4().hex[:12]
    save_name = f"{file_id}.{ext}"
    save_path = _safe_resolve_path(upload_base, user_id_str, save_name)

    # L-03 修复：复用批量端点的处理顺序（先读头部校验 MIME 再落盘 + 安全扫描），
    # 失败清理由 _validate_and_save_upload 的 finally 保证，避免未校验文件先落盘
    size = await _validate_and_save_upload(file, save_path, category)

    logger.info("User %s uploaded %s (%d bytes)", current_user.id, save_name, size)

    # P2-33 第二批：改调统一审计 helper SSOT（ip 由 helper 从 request 取）
    canonical_url = f"/uploads/{current_user.id}/{save_name}"
    # S5b：响应返回短时签名 URL；审计落 canonical 路径，避免签名参数污染历史记录。
    signed_url = sign_media_url(
        canonical_url,
        user_id=current_user.id,
        tenant_id=current_user.tenant_id,
        role=current_user.role,
    )
    await record_audit(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        action="user_file_upload",
        target_type="user_upload",
        target_id=current_user.id,
        detail={
            "filename": save_name,
            "original_name": file.filename,
            "size": size,
            "category": category,
            "content_type": file.content_type,
            "url": canonical_url,
        },
        request=request,
        tenant_id=current_user.tenant_id,
    )
    await db.commit()

    return ok(
        {
            "url": signed_url,
            "filename": save_name,
            "original_name": html.escape(file.filename),
            "size": size,
            "content_type": file.content_type,
        }
    )


@router.post("/batch", response_model=ApiResponse[UploadBatchResult], responses=COMMON_ERROR_RESPONSES)
@limiter.limit("10/minute")
async def upload_batch(
    request: Request,
    current_user: Annotated[User, Depends(require_permission("user.settings.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    files: list[UploadFile] = File(...),
    category: str | None = None,
) -> dict:
    if len(files) > 10:
        raise HTTPException(status_code=400, detail="最多同时上传10个文件")

    content_length = request.headers.get("content-length")
    if (
        content_length
        and content_length.isdigit()
        and int(content_length)
        > MAX_FILE_SIZE * len(files) + _UPLOAD_MULTIPART_OVERHEAD
    ):
        raise HTTPException(status_code=400, detail="批量上传总大小超过限制")

    # L-19 修复：验证 category 参数，避免传入未知 category 跳过扩展名检查
    category = _validate_category(category)

    upload_base = _resolve_upload_dir()
    upload_base.mkdir(parents=True, exist_ok=True)
    user_id_str = str(current_user.id)
    user_dir = upload_base / user_id_str
    user_dir.mkdir(parents=True, exist_ok=True)

    # P2: 信号量约束的并行处理（替代串行循环），关闭 M-API-10 TODO。
    # 单文件失败只影响自身结果项；空文件名项在 _process_batch_file 内标记 skipped 后过滤。
    _sem = asyncio.Semaphore(_BATCH_CONCURRENCY)

    async def _bounded(f: UploadFile) -> dict:
        async with _sem:
            return await _process_batch_file(
                f,
                category,
                upload_base,
                user_id_str,
                current_user.id,
                tenant_id=current_user.tenant_id,
                actor_role=current_user.role,
            )

    results = [
        r
        for r in await asyncio.gather(*(_bounded(f) for f in files))
        if not r.pop("skipped", False)
    ]

    # P2-33 第二批：改调统一审计 helper SSOT（同上）
    success_count = sum(1 for r in results if "error" not in r)
    failed_count = len(results) - success_count
    await record_audit(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        action="user_file_upload_batch",
        target_type="user_upload",
        target_id=current_user.id,
        detail={
            "total_count": len(results),
            "success_count": success_count,
            "failed_count": failed_count,
            "category": category,
            "items": [
                {"filename": r.get("filename"), "size": r.get("size")} for r in results if "error" not in r
            ][:20],
        },
        request=request,
        tenant_id=current_user.tenant_id,
    )
    await db.commit()

    return ok({"items": results, "count": len(results)})
