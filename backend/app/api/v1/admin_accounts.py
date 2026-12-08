"""平台管理员账号生命周期端点。"""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.openapi_responses import COMMON_ERROR_RESPONSES
from app.core.response import ok
from app.core.tenant_context import require_platform_admin
from app.models.user import User
from app.schemas.admin_account import (
    AccountCreateRequest,
    AccountListResponse,
    AccountMutationResponse,
    AccountPasswordResetRequest,
    AccountRoleUpdateRequest,
    AccountStatusUpdateRequest,
)
from app.schemas.common import ApiResponse
from app.services.admin_account_service import AdminAccountService

router = APIRouter(prefix="/admin/accounts", tags=["admin-accounts"])

PlatformAdmin = Annotated[User, Depends(require_platform_admin())]
DbSession = Annotated[AsyncSession, Depends(get_db)]


@router.get("", response_model=ApiResponse[AccountListResponse], responses=COMMON_ERROR_RESPONSES)
async def list_accounts(
    current_user: PlatformAdmin,
    db: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    role: Literal["user", "counselor", "admin"] | None = None,
    status: Literal["active", "inactive"] | None = None,
    keyword: str | None = Query(default=None, max_length=100),
) -> dict:
    data = await AdminAccountService(db).list_accounts(
        current_user,
        page=page,
        page_size=page_size,
        role=role,
        status=status,
        keyword=keyword,
    )
    return ok(data)


@router.post("", response_model=ApiResponse[AccountMutationResponse], responses=COMMON_ERROR_RESPONSES)
async def create_account(
    payload: AccountCreateRequest,
    request: Request,
    current_user: PlatformAdmin,
    db: DbSession,
) -> dict:
    data = await AdminAccountService(db).create_account(current_user, payload, request)
    return ok(data)


@router.patch("/{user_id}/status", response_model=ApiResponse[AccountMutationResponse], responses=COMMON_ERROR_RESPONSES)
async def update_account_status(
    user_id: int,
    payload: AccountStatusUpdateRequest,
    request: Request,
    current_user: PlatformAdmin,
    db: DbSession,
) -> dict:
    data = await AdminAccountService(db).update_status(
        current_user, user_id, payload.status, request
    )
    return ok(data)


@router.patch("/{user_id}/role", response_model=ApiResponse[AccountMutationResponse], responses=COMMON_ERROR_RESPONSES)
async def update_account_role(
    user_id: int,
    payload: AccountRoleUpdateRequest,
    request: Request,
    current_user: PlatformAdmin,
    db: DbSession,
) -> dict:
    data = await AdminAccountService(db).update_role(
        current_user, user_id, payload.role, request
    )
    return ok(data)


@router.post("/{user_id}/reset-password", response_model=ApiResponse[AccountMutationResponse], responses=COMMON_ERROR_RESPONSES)
async def reset_account_password(
    user_id: int,
    payload: AccountPasswordResetRequest,
    request: Request,
    current_user: PlatformAdmin,
    db: DbSession,
) -> dict:
    data = await AdminAccountService(db).reset_password(
        current_user, user_id, payload.new_password, request
    )
    return ok(data)
