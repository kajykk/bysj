"""调度器任务域：上传目录/实验产物清理（SEC-AUDIT-07 引用保护）。（W2-1c 2026-12-02，自 app/tasks/scheduler.py 按任务域拆出）"""

from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.degradation import record_silent_degradation
from app.core.paths import PUBLIC_DIRS, resolve_upload_dir
from app.models.admin import OperationLog
from app.models.counselor import CounselorProfile
from app.models.user import User

logger = logging.getLogger(__name__)


def _collect_upload_ref(raw: str | None, referenced: set[str]) -> None:
    """从 URL/JSON 字符串中提取 ``{user_id}/{filename}`` 上传相对路径并加入集合.

    SEC-AUDIT-07: 清理前保护仍被 DB 引用的文件. 只识别 ``/uploads/{数字}/{文件名}``
    形态的私有文件引用; 公共目录 (audio/content) 不参与清理, 无需收集.
    """
    if not raw:
        return
    path = raw.split("?", 1)[0]
    parts = path.split("/")
    if len(parts) >= 4 and parts[1] == "uploads" and parts[2].isdigit():
        referenced.add("/".join(parts[2:]))


async def _load_referenced_upload_paths() -> set[str]:
    """从 DB 加载仍被引用的上传文件相对路径集合 (``{user_id}/{filename}``).

    引用来源:
    1. ``User.avatar_url`` (头像)
    2. ``CounselorProfile.certificate_url`` (咨询师证书)
    3. ``OperationLog`` ``user_file_upload`` 审计日志 (detail JSON 内 url 字段)

    SEC-AUDIT-07: 修复原实现"文档声称检查 DB 引用但实际未查询"的缺口.
    查询失败时降级为空集合 (仅凭过期时间清理, 保证定时任务不中断), 记录 warning.
    """
    referenced: set[str] = set()
    try:
        async with AsyncSessionLocal() as db:
            avatar_stmt = select(User.avatar_url).where(User.avatar_url.is_not(None))
            for (avatar_url,) in (await db.execute(avatar_stmt)).all():
                _collect_upload_ref(avatar_url, referenced)

            cert_stmt = select(CounselorProfile.certificate_url).where(
                CounselorProfile.certificate_url.is_not(None)
            )
            for (cert_url,) in (await db.execute(cert_stmt)).all():
                _collect_upload_ref(cert_url, referenced)

            log_stmt = select(OperationLog.detail).where(
                OperationLog.action_type == "user_file_upload",
                OperationLog.detail.is_not(None),
            )
            for (detail,) in (await db.execute(log_stmt)).all():
                try:
                    parsed = json.loads(detail)
                    if isinstance(parsed, dict):
                        _collect_upload_ref(parsed.get("url"), referenced)
                    else:
                        _collect_upload_ref(detail, referenced)
                except (json.JSONDecodeError, TypeError):
                    _collect_upload_ref(detail, referenced)
    except Exception as exc:
        logger.warning(
            "upload 引用查询失败, 降级为无引用清理 (仅按过期时间): %s", exc,
            exc_info=True,
        )
        # P2-35 第六批：降级后清理只按过期时间判据，**仍被引用的上传文件
        # 可能被误删**（引用集合退化为空 = 一切都"无引用"）—— 属真降级，
        # 接 silent_degradation_total 使其在 /metrics 可见。
        record_silent_degradation(
            "tasks.scheduler.upload_reference_query_failed"
        )
    return referenced


def _cleanup_uploads_dir_impl(max_age_days: int = 30, referenced: set[str] | None = None) -> int:
    """清理 uploads/ 目录的同步实现 (供 Celery 任务调用).

    Args:
        max_age_days: 文件最大保留天数 (默认 30 天)
        referenced: DB 中仍被引用的文件相对路径集合 (``{user_id}/{filename}``);
            None 或空集表示不启用 DB 引用保护.

    Returns:
        删除的文件数

    ISS-050 已知限制: 基于 st_mtime 清理，可被 touch 命令重置 (延长文件保留期)。
    生产环境如需强一致, 应在文件上传时记录创建时间到独立元数据表, 或改用
    DB 创建时间驱动清理 (SEC-AUDIT-07 已保证被引用的文件不会被误删).
    """
    uploads_dir = resolve_upload_dir()
    if not uploads_dir.exists():
        logger.info("uploads/ directory does not exist, skip cleanup")
        return 0

    cutoff = datetime.now(UTC).timestamp() - max_age_days * 86400
    removed = 0
    referenced = referenced or set()

    for entry in uploads_dir.iterdir():
        if not entry.is_dir():
            continue
        # 跳过公共目录 (audio/content)
        if entry.name in PUBLIC_DIRS:
            continue
        # 仅清理数字命名的用户目录 (user_id)
        if not entry.name.isdigit():
            continue
        # 遍历用户目录中的文件
        for file_path in entry.rglob("*"):
            if not file_path.is_file():
                continue
            try:
                rel_path = file_path.relative_to(uploads_dir).as_posix()
                # SEC-AUDIT-07: 跳过仍被 DB 引用的文件 (头像/证书/上传记录)
                if rel_path in referenced:
                    logger.debug("skip DB-referenced upload: %s", rel_path)
                    continue
                stat = file_path.stat()
                # 使用 mtime 作为删除依据 (atime 在很多 FS 上不可靠)
                # ISS-050 已知限制: mtime 可被 touch 命令重置，见函数 docstring 中的 TODO
                if stat.st_mtime < cutoff:
                    file_path.unlink(missing_ok=True)
                    removed += 1
            except OSError as exc:
                logger.debug("skip file %s: %s", file_path, exc)

        # 如果用户目录已空, 删除空目录
        try:
            if not any(entry.iterdir()):
                entry.rmdir()
        except OSError:
            pass

    return removed


def _cleanup_experiment_artifacts_impl(keep_recent: int = 10) -> int:
    """清理 experiment_trainer artifact 的同步实现.

    Args:
        keep_recent: 保留最近 N 个训练产物目录 (默认 10)

    Returns:
        删除的目录数
    """
    from app.core.config import settings
    from app.core.model_registry import MODEL_PATHS

    trained_root = Path(settings.model_dir) / "trained"
    if not trained_root.exists():
        logger.info("trained/ directory does not exist, skip cleanup")
        return 0

    # 收集所有训练产物目录
    artifacts: list[tuple[Path, float]] = []
    for entry in trained_root.iterdir():
        if not entry.is_dir():
            continue
        # 用 mtime 作为排序依据
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        artifacts.append((entry, mtime))

    if len(artifacts) <= keep_recent:
        return 0

    # 按 mtime 降序排序 (最新的在前), 保留前 keep_recent 个
    artifacts.sort(key=lambda x: x[1], reverse=True)
    to_remove = artifacts[keep_recent:]

    # 收集所有注册的模型路径 (绝对路径), 防止误删 active 模型
    # AUDIT-2026-09-28-P0-3 修复：原实现在此处 `except Exception: pass`。
    # 一旦任一模型路径解析失败（配置缺失 / 路径不存在 / 权限问题），保护集就会残缺，
    # 后续 `str(file_path.resolve()) in active_paths` 判定随即失效，
    # 可能导致 shutil.rmtree 删除**正在服务的模型文件**（线上推理直接 503）。
    # 保护集是删除前的最后一道闸：宁可整个清理中止，也不能带残缺保护集继续删。
    # P0-FIX-2026-10-11: 保护集必须同时覆盖**目录型**模型。
    # 原实现只收集 `Path(model_path).resolve()`（可能是目录），比对侧却只遍历
    # `is_file()` 的文件，两者永远不相等 → 对 BERT 这类目录型模型（见
    # core/model_engine/loading.py 的 AutoTokenizer.from_pretrained(model_path)）
    # 保护判定恒 False，shutil.rmtree 会直接删除**正在服务的模型目录**，
    # 线上推理 503 且模型文件物理删除不可恢复。
    # 因此拆成「文件集」+「目录集」，目录侧改用前缀匹配。
    active_paths: set[str] = set()
    active_dirs: set[str] = set()
    for model_name, model_path_str in MODEL_PATHS.items():
        try:
            resolved = str(Path(model_path_str).resolve())
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "AUDIT-P0-3 解析注册模型路径失败, 中止本次产物清理以避免误删: "
                "model=%s path=%r error=%s",
                model_name,
                model_path_str,
                exc,
            )
            # AUDIT-2026-10-05: 该失败会中止清理并raise, 但保护集残缺的风险是
            # "误删正在服务的模型文件 -> 线上推理 503", 后果为 P0, 必须上报。
            try:
                from app.core.sentry import capture_exception

                capture_exception(
                    exc,
                    model_name=model_name,
                    model_path=model_path_str,
                    module="scheduler.model_artifact_cleanup",
                )
            except Exception:  # noqa: BLE001
                logger.debug("Sentry capture_exception 调用失败", exc_info=True)
            raise RuntimeError(
                f"active model path 解析失败, 产物清理已中止 (model={model_name}): {exc}"
            ) from exc

        active_paths.add(resolved)
        # 目录型模型（BERT 等）：单独收录，比对时用前缀匹配
        if Path(model_path_str).is_dir():
            active_dirs.add(resolved)

    def _is_protected(resolved_path: str) -> bool:
        """判定某个已解析路径是否落在 active 模型保护集内。"""
        if resolved_path in active_paths:
            return True
        # 目录型模型：路径本身或其下任意文件都受保护
        for active_dir in active_dirs:
            if resolved_path == active_dir or resolved_path.startswith(active_dir + os.sep):
                return True
        return False

    removed = 0
    for entry, _ in to_remove:
        try:
            # 安全检查: 如果目录中的文件被注册为 active 模型, 跳过
            is_active = False

            # P0-FIX-2026-10-11: 先校验 entry 自身 —— 目录型模型（BERT）的注册路径
            # 就是该目录，仅遍历文件永远命中不到。
            try:
                if _is_protected(str(entry.resolve())):
                    is_active = True
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "AUDIT-P0-3 无法解析产物目录真实路径, 保守跳过删除: "
                    "entry=%s error=%s",
                    entry,
                    exc,
                )
                is_active = True

            if not is_active:
                for file_path in entry.rglob("*"):
                    if file_path.is_file():
                        try:
                            if _is_protected(str(file_path.resolve())):
                                is_active = True
                                break
                        except Exception as exc:  # noqa: BLE001
                            # AUDIT-2026-09-28-P0-3: resolve 失败意味着无法判定该
                            # 文件的真实位置，保守视为 active 并跳过删除——
                            # 宁可少清理一个目录，也不可误删在服模型。
                            logger.warning(
                                "AUDIT-P0-3 无法解析产物文件真实路径, 保守跳过删除: "
                                "entry=%s file=%s error=%s",
                                entry,
                                file_path,
                                exc,
                            )
                            is_active = True
                            break
            if is_active:
                logger.info("skip cleanup: %s contains active model artifact", entry)
                continue
            import shutil

            shutil.rmtree(entry, ignore_errors=False)
            removed += 1
        except OSError as exc:
            logger.warning("failed to remove artifact dir %s: %s", entry, exc)

    return removed
