from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import require_role
from app.core.exceptions import ServiceException
from app.core.openapi_responses import COMMON_ERROR_RESPONSES
from app.core.response import ok
from app.models.user import User
from app.schemas.common import ApiResponse
from app.schemas.warning import WarningSettingsUpdateRequest
from app.services.warning_service import (
    WarningService,
    warning_settings_effectiveness,
)

router = APIRouter(prefix="/user", tags=["user-warning"])


@router.get("/warnings", response_model=ApiResponse, responses=COMMON_ERROR_RESPONSES)
async def list_warnings(
    current_user: Annotated[User, Depends(require_role("user"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    is_read: bool | None = Query(default=None),
    risk_level: int | None = Query(default=None, ge=0, le=4),
) -> dict:
    service = WarningService(db)
    # M6 修复：将 risk_level 下推到 service，在 SQL 层过滤，避免 total 被错误覆盖
    data = await service.list_warnings(
        current_user.id, page, page_size, is_read, risk_level=risk_level
    )
    for item in data.get("items", []):
        item.setdefault("physiological_score", None)
        item.setdefault("fusion_detail", None)
    return ok(data)


@router.get("/warnings/stats", response_model=ApiResponse, responses=COMMON_ERROR_RESPONSES)
async def get_warning_stats(
    current_user: Annotated[User, Depends(require_role("user"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """预警统计（SQL 层聚合）。

    P1-15 / F-03：替代前端 ``page_size:200`` 拉全量到浏览器 filter 的做法 ——
    数据超 200 条时分子截断、分母不截断，统计结果是错的。口径与
    ``list_warnings`` 响应字段一致（见 WarningService.get_stats 文档）。
    """
    service = WarningService(db)
    return ok(await service.get_stats(current_user.id))


@router.put(
    "/warnings/{warning_id}/read",
    response_model=ApiResponse,
    responses=COMMON_ERROR_RESPONSES,
)
async def mark_warning_read(
    warning_id: int,
    request: Request,
    current_user: Annotated[User, Depends(require_role("user"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    service = WarningService(db)
    # P2-33 第五批：审计上下文穿入服务层（request 取 ip，tenant 做列归属）
    success = await service.mark_read(
        current_user.id, warning_id, request=request, tenant_id=current_user.tenant_id
    )
    if not success:
        raise HTTPException(status_code=404, detail="预警不存在")
    return ok({"message": "已标记为已读"})


@router.put(
    "/warnings/read-all", response_model=ApiResponse, responses=COMMON_ERROR_RESPONSES
)
async def mark_all_warning_read(
    request: Request,
    current_user: Annotated[User, Depends(require_role("user"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    service = WarningService(db)
    count = await service.mark_all_read(
        current_user.id, request=request, tenant_id=current_user.tenant_id
    )
    return ok({"message": "全部标记为已读", "count": count})


@router.get(
    "/warning-settings", response_model=ApiResponse, responses=COMMON_ERROR_RESPONSES
)
async def get_warning_setting(
    current_user: Annotated[User, Depends(require_role("user"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    service = WarningService(db)
    setting = await service.get_setting(current_user.id)
    # M12 修复（ROUND_19）：**生效状态显式声明**。
    # quiet_hours_* 与 notify_channels 此前"能存、能读、能回显，但没有任何
    # 分发链路消费"，用户会以为免打扰/渠道过滤已经生效。现在 API 直接告诉
    # 调用方每一项是否生效 —— 与文档、日志告警三处一致，不再让状态隐形。
    # threshold_level 已真正参与预警判定（risk_service_warning），故为 True。
    return ok(
        {
            "notify_channels": setting.notify_channels,
            "threshold_level": setting.threshold_level,
            "quiet_hours_start": (
                setting.quiet_hours_start.isoformat()
                if setting.quiet_hours_start
                else None
            ),
            "quiet_hours_end": (
                setting.quiet_hours_end.isoformat() if setting.quiet_hours_end else None
            ),
            # R05：生效状态由 warning_service 的唯一事实源派生（GET/PUT 同一份）。
            **warning_settings_effectiveness(),
        }
    )


@router.put(
    "/warning-settings", response_model=ApiResponse, responses=COMMON_ERROR_RESPONSES
)
async def update_warning_setting(
    payload: WarningSettingsUpdateRequest,
    request: Request,
    current_user: Annotated[User, Depends(require_role("user"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    service = WarningService(db)
    data = payload.model_dump()
    # R05 / D3：非生效字段（notify_channels / quiet_hours_*）值非空时直接拒绝，
    # 不写库、不写成功更新审计，只落一条"被拒绝"审计。此前这些字段能存能回显
    # 但没有任何分发链路消费，等于让用户误以为免打扰/渠道过滤已生效。
    rejected = await service.reject_non_effective_update(
        current_user.id,
        data,
        request=request,
        tenant_id=current_user.tenant_id,
    )
    if rejected:
        raise ServiceException(
            code="SETTING_NOT_EFFECTIVE",
            message=(
                "以下配置在当前版本不参与预警分发，已拒绝写入: "
                + ", ".join(rejected)
            ),
            status_code=409,
            details={
                "not_effective": rejected,
                **warning_settings_effectiveness(),
            },
        )
    await service.update_setting(
        current_user.id, data, request=request, tenant_id=current_user.tenant_id
    )
    # R05：成功响应同样返回生效状态，不能只回"设置已更新"。
    return ok({"message": "设置已更新", **warning_settings_effectiveness()})
