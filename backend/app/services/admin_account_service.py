"""平台管理员账号生命周期服务。

所有查询和变更固定在平台默认租户内；授权范围按操作者角色显式计算，
不依赖角色继承矩阵，避免 admin/super_admin 被隐式赋予对同级或更高级
账号的管理权。
"""
from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.contracts import (
    DEFAULT_TENANT_ID,
    USER_ROLE_ADMIN,
    USER_ROLE_COUNSELOR,
    USER_ROLE_SUPER_ADMIN,
    USER_ROLE_USER,
    USER_STATUS_ACTIVE,
    USER_STATUS_DELETED,
    USER_STATUS_INACTIVE,
)
from app.core.exceptions import ServiceError
from app.core.pii_crypto import blind_index_candidates, compute_blind_index, mask_pii
from app.core.security import get_password_hash_async
from app.models.counselor import CounselorProfile
from app.models.user import User, UserProfile
from app.schemas.admin_account import AccountCreateRequest
from app.services.auth_service import AuthService


def _mask_account_email(value: str) -> str:
    """保留邮箱域名与少量本地字符，供管理员辨认账号但不展示完整邮箱。"""
    local, separator, domain = value.partition("@")
    if not separator:
        return mask_pii(value, keep_first=2)
    visible = local[:2]
    return f"{visible}{'*' * max(1, len(local) - len(visible))}@{domain}"


MANAGEABLE_ROLES = {USER_ROLE_USER, USER_ROLE_COUNSELOR}
ADMIN_ROLES = {USER_ROLE_ADMIN, USER_ROLE_SUPER_ADMIN}
ALL_MANAGEABLE_ROLES = MANAGEABLE_ROLES | {USER_ROLE_ADMIN}


def _token_version_from_request(request: Request | None, actor: User) -> int:
    payload = getattr(getattr(request, "state", None), "token_payload", None)
    value = payload.get("ver") if isinstance(payload, dict) else None
    if value is None:
        value = getattr(actor, "token_version", 0)
    if not isinstance(value, int) or isinstance(value, bool):
        return 0
    return value


def _error(message: str, *, status_code: int = 400, code: str = "ACCOUNT_OPERATION_REJECTED") -> ServiceError:
    return ServiceError(
        message,
        code=code,
        status_code=status_code,
        tenant_id=DEFAULT_TENANT_ID,
    )


class AdminAccountService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @staticmethod
    def _is_super_admin(actor: User) -> bool:
        return actor.role == USER_ROLE_SUPER_ADMIN

    def _visible_roles(self, actor: User) -> set[str]:
        return ALL_MANAGEABLE_ROLES if self._is_super_admin(actor) else set(MANAGEABLE_ROLES)

    def _can_manage(self, actor: User, target: User) -> bool:
        if (
            actor.tenant_id != DEFAULT_TENANT_ID
            or actor.status != USER_STATUS_ACTIVE
            or actor.role not in ADMIN_ROLES
        ):
            return False
        if target.tenant_id != DEFAULT_TENANT_ID or target.status == USER_STATUS_DELETED:
            return False
        if actor.id == target.id:
            # 自我保护在具体操作中给出更明确的错误，包括 super_admin 自己。
            return True
        if target.role == USER_ROLE_SUPER_ADMIN:
            return False
        return target.role in self._visible_roles(actor)

    def _assert_can_manage(self, actor: User, target: User) -> None:
        if not self._can_manage(actor, target):
            # 跨租户、不存在、super_admin 与越权目标统一 404，避免账号存在性探测。
            raise _error("目标账号不存在或无权操作", status_code=404, code="ACCOUNT_NOT_FOUND")

    async def _get_target(self, actor: User, user_id: int) -> User:
        target = (
            await self.db.execute(
                select(User).where(
                    User.id == user_id,
                    User.tenant_id == DEFAULT_TENANT_ID,
                )
            )
        ).scalar_one_or_none()
        if target is None:
            raise _error("目标账号不存在或无权操作", status_code=404, code="ACCOUNT_NOT_FOUND")
        self._assert_can_manage(actor, target)
        return target

    async def list_accounts(
        self,
        actor: User,
        *,
        page: int,
        page_size: int,
        role: str | None = None,
        status: str | None = None,
        keyword: str | None = None,
    ) -> dict[str, Any]:
        conditions = [
            User.status != USER_STATUS_DELETED,
            # 自己的账号仅用于在界面中展示并禁用危险操作；同级/更高级的
            # 其他管理员仍不可见，不能借筛选探测其存在。
            or_(User.role.in_(self._visible_roles(actor)), User.id == actor.id),
        ]
        if role:
            conditions.append(User.role == role)
        if status:
            conditions.append(User.status == status)
        if keyword:
            normalized = keyword.strip()
            escaped = normalized.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            username_match = User.username.ilike(f"%{escaped}%", escape="\\")
            if "@" in normalized:
                # 同一关键词同时尝试用户名模糊与完整邮箱精确，避免用户名
                # 含 @ 时被误路由到邮箱搜索。
                conditions.append(
                    or_(
                        username_match,
                        User.email_hash.in_(blind_index_candidates(normalized, "email")),
                    )
                )
            else:
                conditions.append(username_match)

        total = (
            await self.db.execute(
                select(func.count(User.id)).where(
                    User.tenant_id == DEFAULT_TENANT_ID, *conditions
                )
            )
        ).scalar_one()
        rows = (
            await self.db.execute(
                select(User)
                .where(User.tenant_id == DEFAULT_TENANT_ID, *conditions)
                .order_by(User.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()

        user_ids = [user.id for user in rows]
        nickname_map: dict[int, str] = {}
        counselor_ids: set[int] = set()
        if user_ids:
            profiles = (
                await self.db.execute(
                    select(UserProfile.user_id, UserProfile.nickname).where(
                        UserProfile.user_id.in_(user_ids)
                    )
                )
            ).all()
            nickname_map = {user_id: nickname for user_id, nickname in profiles}
            counselor_ids = set(
                (
                    await self.db.execute(
                        select(CounselorProfile.user_id).where(
                            CounselorProfile.user_id.in_(user_ids)
                        )
                    )
                ).scalars().all()
            )

        items = [
            {
                "id": user.id,
                "username": user.username,
                "email": _mask_account_email(user.email),
                "role": user.role,
                "status": user.status,
                "tenant_id": user.tenant_id,
                "nickname": nickname_map.get(user.id) or user.username,
                "has_counselor_profile": user.id in counselor_ids,
                "must_change_password": bool(user.must_change_password),
                "last_login_at": user.last_login_at,
                "created_at": user.created_at,
            }
            for user in rows
        ]
        return {"items": items, "total": total, "page": page, "page_size": page_size}

    async def create_account(
        self, actor: User, payload: AccountCreateRequest, request: Request
    ) -> dict[str, Any]:
        if payload.role not in self._visible_roles(actor):
            raise _error("无权创建该角色的账号", status_code=403, code="ACCOUNT_ROLE_FORBIDDEN")
        # 创建管理员同样改变管理员集合；先串行化并重读 actor，避免鉴权后
        # 发生的降权/停用在密码哈希期间仍然创建高权限账号。
        actor, _ = await self._lock_and_reload(actor, actor, request=request)
        if payload.role not in self._visible_roles(actor):
            raise _error("无权创建该角色的账号", status_code=403, code="ACCOUNT_ROLE_FORBIDDEN")

        email_hash = compute_blind_index(payload.email, "email")
        exists = (
            await self.db.execute(
                select(User.id)
                .where(
                    User.tenant_id == DEFAULT_TENANT_ID,
                    or_(
                        User.username == payload.username,
                        User.email_hash.in_(blind_index_candidates(payload.email, "email")),
                    ),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if exists is not None:
            raise _error("用户名或邮箱已存在", status_code=409, code="ACCOUNT_ALREADY_EXISTS")

        user = User(
            username=payload.username,
            email=str(payload.email),
            email_hash=email_hash,
            password_hash=await get_password_hash_async(payload.password),
            role=payload.role,
            status=USER_STATUS_ACTIVE,
            tenant_id=DEFAULT_TENANT_ID,
            must_change_password=True,
            token_version=0,
        )
        self.db.add(user)
        try:
            await self.db.flush()
            self.db.add(
                UserProfile(
                    user_id=user.id,
                    nickname=payload.nickname or payload.username,
                )
            )
            if payload.role == USER_ROLE_COUNSELOR:
                self.db.add(
                    CounselorProfile(
                        user_id=user.id,
                        license_number=payload.license_number,
                        specialty=payload.specialty,
                    )
                )
            await record_audit(
                self.db,
                actor_id=actor.id,
                actor_role=actor.role,
                action="admin_account_create",
                target_type="user",
                target_id=user.id,
                detail={"role": user.role, "status": user.status},
                request=request,
                tenant_id=DEFAULT_TENANT_ID,
            )
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise _error("用户名或邮箱已存在", status_code=409, code="ACCOUNT_ALREADY_EXISTS") from exc

        return self._mutation_result(user)

    async def update_status(
        self, actor: User, user_id: int, status: str, request: Request
    ) -> dict[str, Any]:
        target = await self._get_target(actor, user_id)
        if target.id == actor.id:
            raise _error("不能停用自己的账号", status_code=409, code="ACCOUNT_SELF_PROTECTED")
        actor, target = await self._lock_and_reload(actor, target, request=request)
        if target.status == status:
            return self._mutation_result(target)
        if status == USER_STATUS_INACTIVE and target.role in ADMIN_ROLES:
            await self._assert_not_last_active_admin(target)

        previous = target.status
        target.status = status
        await AuthService(self.db).invalidate_user_sessions(target)
        await self._audit_and_commit(
            actor,
            target,
            action="admin_account_status_change",
            detail={"from": previous, "to": status},
            request=request,
        )
        await AuthService.notify_sessions_revoked(target.id)
        return self._mutation_result(target)

    async def update_role(
        self, actor: User, user_id: int, new_role: str, request: Request
    ) -> dict[str, Any]:
        target = await self._get_target(actor, user_id)
        if target.id == actor.id:
            raise _error("不能调整自己的角色", status_code=409, code="ACCOUNT_SELF_PROTECTED")
        if new_role not in self._visible_roles(actor):
            raise _error("无权调整为该角色", status_code=403, code="ACCOUNT_ROLE_FORBIDDEN")
        actor, target = await self._lock_and_reload(actor, target, request=request)
        if new_role not in self._visible_roles(actor):
            raise _error("无权调整为该角色", status_code=403, code="ACCOUNT_ROLE_FORBIDDEN")
        if target.role == new_role:
            return self._mutation_result(target)
        if target.role in ADMIN_ROLES and new_role not in ADMIN_ROLES:
            await self._assert_not_last_active_admin(target)

        previous = target.role
        target.role = new_role
        if new_role == USER_ROLE_COUNSELOR:
            profile = (
                await self.db.execute(
                    select(CounselorProfile.id).where(CounselorProfile.user_id == target.id)
                )
            ).scalar_one_or_none()
            if profile is None:
                self.db.add(CounselorProfile(user_id=target.id))
        await AuthService(self.db).invalidate_user_sessions(target)
        await self._audit_and_commit(
            actor,
            target,
            action="admin_account_role_change",
            detail={"from": previous, "to": new_role},
            request=request,
        )
        await AuthService.notify_sessions_revoked(target.id)
        return self._mutation_result(target)

    async def reset_password(
        self, actor: User, user_id: int, new_password: str, request: Request
    ) -> dict[str, Any]:
        target = await self._get_target(actor, user_id)
        if target.id == actor.id:
            raise _error("不能通过管理员接口重置自己的密码，请使用自助修改密码", status_code=409, code="ACCOUNT_SELF_PROTECTED")
        actor, target = await self._lock_and_reload(actor, target, request=request)
        target.password_hash = await get_password_hash_async(new_password)
        target.must_change_password = True
        await AuthService(self.db).invalidate_user_sessions(target)
        await self._audit_and_commit(
            actor,
            target,
            action="admin_account_password_reset",
            detail={"must_change_password": True},
            request=request,
        )
        await AuthService.notify_sessions_revoked(target.id)
        return self._mutation_result(target)

    async def _lock_and_reload(
        self, actor: User, target: User, request: Request | None = None
    ) -> tuple[User, User]:
        """串行化同一租户内的管理员角色/状态变更并重读授权对象。

        PostgreSQL 按固定顺序锁定当前平台管理员集合；SQLite 对同一集合执行
        no-op UPDATE 取得数据库写锁（其写事务天然串行）。等待锁之后必须重读
        actor/target，不能沿用鉴权依赖或本事务先前读到的旧角色/状态。
        """
        # 必须在任何可能等待的 SQL 之前保存请求鉴权时的版本。等待期间若
        # 另一事务重置了 actor 密码，即使其角色/状态未变，旧 token 也不能
        # 在获得锁后继续完成高权限操作。
        expected_version = _token_version_from_request(request, actor)
        dialect = self.db.bind.dialect.name if self.db.bind is not None else ""
        if dialect == "postgresql":
            await self.db.execute(
                select(User.id)
                .where(
                    User.tenant_id == DEFAULT_TENANT_ID,
                    User.role.in_(ADMIN_ROLES),
                )
                .order_by(User.id)
                .with_for_update()
            )
        else:
            # 不依赖 tenants 种子行是否存在；管理员行是所有合法管理操作的
            # 共同集合。原生 no-op UPDATE 避免触发 ORM updated_at。
            await self.db.execute(
                text(
                    "UPDATE users SET id = id "
                    "WHERE tenant_id = :tenant_id AND role IN ('admin', 'super_admin')"
                ),
                {"tenant_id": DEFAULT_TENANT_ID},
            )
        # 不直接 refresh 鉴权依赖返回的对象：测试覆盖或其他鉴权适配器可能
        # 提供 detached/transient 实例。按 ID 重读并覆盖 Session 中的旧身份，
        # 后续授权和写入统一使用这里返回的受管对象。
        reloaded = (
            await self.db.execute(
                select(User)
                .where(
                    User.id.in_({actor.id, target.id}),
                    User.tenant_id == DEFAULT_TENANT_ID,
                )
                .execution_options(populate_existing=True)
            )
        ).scalars().all()
        users_by_id = {user.id: user for user in reloaded}
        locked_actor = users_by_id.get(actor.id)
        if locked_actor is None:
            raise _error(
                "登录状态已失效，请重新登录",
                status_code=401,
                code="ACCOUNT_SESSION_STALE",
            )
        locked_target = users_by_id.get(target.id)
        if locked_target is None:
            raise _error("目标账号不存在或无权操作", status_code=404, code="ACCOUNT_NOT_FOUND")
        actor = locked_actor
        target = locked_target
        current_version = getattr(actor, "token_version", 0)
        if not isinstance(current_version, int) or isinstance(current_version, bool):
            current_version = 0
        if current_version != expected_version:
            raise _error(
                "登录状态已失效，请重新登录",
                status_code=401,
                code="ACCOUNT_SESSION_STALE",
            )
        self._assert_can_manage(actor, target)
        return actor, target

    async def _assert_not_last_active_admin(self, target: User) -> None:
        """在租户写锁内确认不会移除最后一个 active 平台管理员。"""
        stmt = select(User.id).where(
            User.tenant_id == DEFAULT_TENANT_ID,
            User.role.in_(ADMIN_ROLES),
            User.status == USER_STATUS_ACTIVE,
        )
        admin_ids = list((await self.db.execute(stmt)).scalars().all())
        if target.id in admin_ids and len(admin_ids) <= 1:
            raise _error("必须保留至少一个可用平台管理员", status_code=409, code="ACCOUNT_LAST_ADMIN")

    async def _audit_and_commit(
        self,
        actor: User,
        target: User,
        *,
        action: str,
        detail: dict[str, Any],
        request: Request,
    ) -> None:
        await record_audit(
            self.db,
            actor_id=actor.id,
            actor_role=actor.role,
            action=action,
            target_type="user",
            target_id=target.id,
            detail=detail,
            request=request,
            tenant_id=DEFAULT_TENANT_ID,
        )
        await self.db.commit()

    @staticmethod
    def _mutation_result(user: User) -> dict[str, Any]:
        return {
            "id": user.id,
            "username": user.username,
            "role": user.role,
            "status": user.status,
            "must_change_password": bool(user.must_change_password),
        }
