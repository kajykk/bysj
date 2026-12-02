"""租户访问校验中立模块（W2-6 循环收敛，2026-12-03）.

deps.py ↔ tenant_context.py 原本构成运行期循环依赖：

    tenant_context（顶层）→ app.core.deps（ROLE_HIERARCHY, get_current_user）
    deps（函数内 lazy）→ app.core.tenant_context（_check_role_and_tenant）

本模块把两侧共享的纯校验/解析逻辑（``get_request_tenant_id`` /
``_check_role_and_tenant`` 与两个请求上下文常量）下沉至此，只依赖
``app.core.contracts``（常量契约）与 ``app.models.user``（类型注解），
不 import deps / tenant_context，环被打断为两个单向依赖：

    tenant_context → tenant_check → contracts
    deps → tenant_check（顶层，替代原两处函数内 lazy import）

注意：本模块与 ``app/core/tenant_guard.py``（P2-31 租户隔离执行层闸门）是
两回事——后者在 SQLAlchemy 引擎层拦无租户锚点的 SELECT，前者是 FastAPI
依赖层的角色/租户一致性校验。命名刻意区分 guard（引擎闸门）与 check（依赖校验）。

实现自 tenant_context.py / deps.py 逐字迁移，行为零变化；
ROLE_HIERARCHY 定义已下沉 contracts.py（deps re-export 兼容）。
"""

from __future__ import annotations

import logging

from fastapi import HTTPException, Request, status

from app.core.contracts import DEFAULT_TENANT_ID, ROLE_HIERARCHY
from app.models.user import User

logger = logging.getLogger(__name__)

# 请求头名称（原 tenant_context.TENANT_HEADER）
TENANT_HEADER = "X-Tenant-ID"
# request.state 上的属性名（原 tenant_context.TENANT_STATE_KEY）
TENANT_STATE_KEY = "tenant_id"


def get_request_tenant_id(request: Request) -> int:
    """从 request.state 直接读取已解析的 tenant_id（不查库）.

    适用于中间件已解析但无需租户存在性校验的场景。
    若未设置，返回 DEFAULT_TENANT_ID。
    """
    tenant_id = getattr(request.state, TENANT_STATE_KEY, None)
    if isinstance(tenant_id, int):
        return tenant_id
    return DEFAULT_TENANT_ID


def _check_role_and_tenant(
    request: Request,
    current_user: User,
    allowed: set[str],
) -> int:
    """OPT-A6（M-6 修复）：角色层级 + 租户一致性公共校验。

    ``require_role_tenant_scoped`` 与 ``require_platform_admin`` 原各自复制
    约 20 行相同的"角色校验 + 防串租校验"逻辑，收敛于此消除漂移风险。

    Returns:
        用户生效租户 ID（供调用方继续做平台租户限定等后续检查）。

    Raises:
        HTTPException(403): 角色不足或用户租户与请求租户不匹配。
    """
    # 1. 角色校验
    if current_user.role not in ROLE_HIERARCHY:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="权限不足")
    effective = ROLE_HIERARCHY[current_user.role]
    if not effective.intersection(allowed):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="权限不足")

    # 2. 租户上下文一致性校验（防串租）
    request_tenant_id = get_request_tenant_id(request)
    user_tenant_id = current_user.tenant_id if current_user.tenant_id is not None else DEFAULT_TENANT_ID
    if user_tenant_id != request_tenant_id:
        logger.warning(
            "Tenant confusion blocked: user_tenant=%s, request_tenant=%s, user_id=%s",
            user_tenant_id,
            request_tenant_id,
            current_user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="用户租户与请求租户不匹配",
        )
    return user_tenant_id
