"""Phase 4 内容治理 API.

按 Phase 4 计划要求：
- "建立内容治理：文章来源、专业审核人、发布日期、复审周期、下架机制"
- "禁止未经审核的自动生成干预内容直接面向高风险用户"

使用现有 EducationContent.status 字段 + OperationLog 审计日志实现治理工作流：
- POST /content-governance/{id}/review   标记内容已审核
- POST /content-governance/{id}/takedown  下架内容
- POST /content-governance/{id}/restore   恢复内容
- GET  /content-governance/pending        待审核/待复审内容列表
- GET  /content-governance/history/{id}   内容审核历史

仅管理员可访问。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.database import get_db
from app.core.openapi_responses import COMMON_ERROR_RESPONSES
from app.core.rate_limit import limiter
from app.core.response import ok
from app.core.tenant_context import require_platform_admin
from app.models.admin import EducationContent, OperationLog
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.governance import (
    ContentHistoryResult,
    GovernanceActionResult,
    PendingContentList,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/content-governance", tags=["content-governance"])

# 内容状态常量
STATUS_ACTIVE = "active"
STATUS_INACTIVE = "inactive"
STATUS_TAKEDOWN = "takedown"
STATUS_PENDING_REVIEW = "pending_review"

# 默认复审周期（天）
DEFAULT_REVIEW_CYCLE_DAYS = 90


class ReviewRequest(BaseModel):
    """内容审核请求."""

    reviewer_note: str = Field(..., min_length=1, max_length=500, description="审核备注（必填）")
    review_cycle_days: int = Field(
        default=DEFAULT_REVIEW_CYCLE_DAYS,
        ge=7,
        le=365,
        description="复审周期（天），默认 90 天",
    )


class TakedownRequest(BaseModel):
    """内容下架请求."""

    reason: str = Field(..., min_length=1, max_length=500, description="下架原因（必填）")


class RestoreRequest(BaseModel):
    """内容恢复请求."""

    reason: str = Field(..., min_length=1, max_length=500, description="恢复原因（必填）")


def _naive_utc_now() -> datetime:
    """生成 naive UTC datetime（与数据库 DateTime 列兼容）."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


@router.post(
    "/{content_id}/review",
    response_model=ApiResponse[GovernanceActionResult],
    responses=COMMON_ERROR_RESPONSES,
    summary="标记内容已审核（管理员）",
)
@limiter.limit("20/minute")
async def review_content(
    request: Request,
    content_id: int,
    payload: ReviewRequest,
    current_user: Annotated[User, Depends(require_platform_admin())],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    """标记内容已通过审核.

    记录审核人、审核备注和复审周期。审核记录写入 OperationLog。
    如果内容状态为 pending_review，审核后变为 active。
    """
    content = await _get_content_or_404(db, content_id)

    previous_status = content.status
    if content.status == STATUS_PENDING_REVIEW:
        content.status = STATUS_ACTIVE

    await db.flush()

    # P2-33 第一批：改调统一审计 helper SSOT（补 ip_address，原手写版缺失；
    # detail 由分号拼接串改为结构化 dict，便于后续检索）
    await record_audit(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        action="content.review",
        target_type="education_content",
        target_id=content_id,
        detail={
            "reviewer_note": payload.reviewer_note,
            "review_cycle_days": payload.review_cycle_days,
            "previous_status": previous_status,
            "new_status": content.status,
        },
        request=request,
        tenant_id=current_user.tenant_id,
    )
    await db.commit()

    logger.info(
        "Content %s reviewed by admin %s (cycle=%d days)",
        content_id,
        current_user.id,
        payload.review_cycle_days,
    )

    return ok(
        {
            "content_id": content_id,
            "status": content.status,
            "reviewed_by": current_user.id,
            "reviewed_at": _naive_utc_now().isoformat(),
            "review_cycle_days": payload.review_cycle_days,
            "next_review_due": (_naive_utc_now() + timedelta(days=payload.review_cycle_days)).isoformat(),
        }
    )


@router.post(
    "/{content_id}/takedown",
    response_model=ApiResponse[GovernanceActionResult],
    responses=COMMON_ERROR_RESPONSES,
    summary="下架内容（管理员）",
)
@limiter.limit("20/minute")
async def takedown_content(
    request: Request,
    content_id: int,
    payload: TakedownRequest,
    current_user: Annotated[User, Depends(require_platform_admin())],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    """下架内容.

    将内容状态设为 takedown，记录下架原因。下架后内容不再对用户可见。
    """
    content = await _get_content_or_404(db, content_id)

    if content.status == STATUS_TAKEDOWN:
        raise HTTPException(status_code=409, detail="内容已处于下架状态")

    previous_status = content.status
    content.status = STATUS_TAKEDOWN
    await db.flush()

    # P2-33 第一批：改调统一审计 helper SSOT（补 ip_address）
    await record_audit(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        action="content.takedown",
        target_type="education_content",
        target_id=content_id,
        detail={"reason": payload.reason, "previous_status": previous_status},
        request=request,
        tenant_id=current_user.tenant_id,
    )
    await db.commit()

    logger.warning(
        "Content %s taken down by admin %s: %s",
        content_id,
        current_user.id,
        payload.reason,
    )

    return ok(
        {
            "content_id": content_id,
            "status": STATUS_TAKEDOWN,
            "takedown_by": current_user.id,
            "takedown_at": _naive_utc_now().isoformat(),
            "reason": payload.reason,
        }
    )


@router.post(
    "/{content_id}/restore",
    response_model=ApiResponse[GovernanceActionResult],
    responses=COMMON_ERROR_RESPONSES,
    summary="恢复内容（管理员）",
)
@limiter.limit("20/minute")
async def restore_content(
    request: Request,
    content_id: int,
    payload: RestoreRequest,
    current_user: Annotated[User, Depends(require_platform_admin())],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    """恢复已下架的内容.

    将内容状态从 takedown 恢复为 active。
    """
    content = await _get_content_or_404(db, content_id)

    if content.status != STATUS_TAKEDOWN:
        raise HTTPException(status_code=409, detail="内容未处于下架状态，无法恢复")

    content.status = STATUS_ACTIVE
    await db.flush()

    # P2-33 第一批：改调统一审计 helper SSOT（补 ip_address）
    await record_audit(
        db,
        actor_id=current_user.id,
        actor_role=current_user.role,
        action="content.restore",
        target_type="education_content",
        target_id=content_id,
        detail={"reason": payload.reason},
        request=request,
        tenant_id=current_user.tenant_id,
    )
    await db.commit()

    logger.info(
        "Content %s restored by admin %s: %s",
        content_id,
        current_user.id,
        payload.reason,
    )

    return ok(
        {
            "content_id": content_id,
            "status": STATUS_ACTIVE,
            "restored_by": current_user.id,
            "restored_at": _naive_utc_now().isoformat(),
            "reason": payload.reason,
        }
    )


@router.get(
    "/pending",
    response_model=ApiResponse[PendingContentList],
    responses=COMMON_ERROR_RESPONSES,
    summary="待审核/待复审内容列表（管理员）",
)
@limiter.limit("30/minute")
async def list_pending_content(
    request: Request,
    current_user: Annotated[User, Depends(require_platform_admin())],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    """列出待审核或待复审的内容.

    包括：
    - status 为 pending_review 的内容
    - status 为 active 但超过复审周期（默认 90 天）未审核的内容
    """
    # 待审核内容
    # OPT-R2（内存分页修复）：原实现将 pending + overdue 两条查询全量加载到
    # Python 列表后切片分页，内容表增长后每次请求都全表扫描进内存。
    # 改为单条 OR 查询 + CASE 排序（pending 块在前、各自按 created_at 升序，
    # 与原 Python 端合并语义一致）+ 数据库端 offset/limit + count。
    review_due_date = _naive_utc_now() - timedelta(days=DEFAULT_REVIEW_CYCLE_DAYS)

    stmt = (
        select(EducationContent)
        .where(
            or_(
                EducationContent.status == STATUS_PENDING_REVIEW,
                and_(
                    EducationContent.status == STATUS_ACTIVE,
                    EducationContent.created_at < review_due_date,
                ),
            )
        )
        .order_by(
            case(
                (EducationContent.status == STATUS_PENDING_REVIEW, 0),
                else_=1,
            ),
            EducationContent.created_at.asc(),
            # ROUND_24：审核队列是 FIFO（created_at 升序），次级键同向用 asc。
            EducationContent.id.asc(),
        )
    )

    offset = (page - 1) * page_size
    page_items = (await db.execute(stmt.offset(offset).limit(page_size))).scalars().all()
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0

    items = [
        {
            "id": c.id,
            "title": c.title,
            # R09：待审列表需要内容摘要，管理员不必逐条打开内容详情
            "summary": c.summary,
            "content_type": c.content_type,
            "category": c.category,
            "status": c.status,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "needs_review_reason": ("pending_review" if c.status == STATUS_PENDING_REVIEW else "overdue_for_review"),
            "days_since_creation": ((_naive_utc_now() - c.created_at).days if c.created_at else None),
        }
        for c in page_items
    ]

    return ok(
        {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "review_cycle_days": DEFAULT_REVIEW_CYCLE_DAYS,
        }
    )


@router.get(
    "/history/{content_id}",
    response_model=ApiResponse[ContentHistoryResult],
    responses=COMMON_ERROR_RESPONSES,
    summary="内容审核历史（管理员）",
)
@limiter.limit("30/minute")
async def get_content_history(
    request: Request,
    content_id: int,
    current_user: Annotated[User, Depends(require_platform_admin())],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    """获取指定内容的审核历史（从 OperationLog 查询）."""
    # 验证内容存在
    await _get_content_or_404(db, content_id)

    # 查询相关的审核日志
    logs = (
        (
            await db.execute(
                select(OperationLog)
                .where(
                    OperationLog.target_type == "education_content",
                    OperationLog.target_id == content_id,
                    OperationLog.action_type.in_(
                        [
                            "content.review",
                            "content.takedown",
                            "content.restore",
                        ]
                    ),
                )
                .order_by(OperationLog.created_at.desc(), OperationLog.id.desc())
                .limit(100)
            )
        )
        .scalars()
        .all()
    )

    history = [
        {
            "id": log.id,
            "action": log.action_type,
            "operator_id": log.operator_id,
            "operator_role": log.operator_role,
            "detail": log.detail,
            "created_at": log.created_at.isoformat() if log.created_at else None,
        }
        for log in logs
    ]

    return ok(
        {
            "content_id": content_id,
            "history": history,
            "total_events": len(history),
        }
    )


async def _get_content_or_404(db: AsyncSession, content_id: int) -> EducationContent:
    """获取内容或抛出 404."""
    content = (await db.execute(select(EducationContent).where(EducationContent.id == content_id))).scalar_one_or_none()

    if content is None:
        raise HTTPException(status_code=404, detail="内容不存在")
    return content
