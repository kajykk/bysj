import hashlib
import hmac
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from jwt import PyJWTError
from sqlalchemy import and_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.config import settings
from app.core.contracts import DEFAULT_TENANT_ID, USER_ROLE_USER
from app.core.pii_crypto import blind_index_candidates, compute_blind_index
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    get_password_hash_async,
    verify_password_async,
)
from app.models.auth import RefreshTokenSession
from app.models.user import User, UserProfile
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    UpdateProfileRequest,
)
from app.services.email_service import EmailService

# P1-E 修复：添加 logger 记录密码验证异常，防止服务端异常被静默吞掉
logger = logging.getLogger(__name__)

# 六位邮箱验证码：只存 HMAC 摘要，不存明文；单码最多尝试 5 次，
# 同一账号每小时最多 10 次失败，限制低熵验证码的暴力枚举空间。
_RESET_CODE_MAX_ATTEMPTS = 5
_RESET_CODE_MAX_FAILURES_PER_HOUR = 10
_RESET_FAILURE_WINDOW_SECONDS = 3600


def _generate_password_reset_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _hash_password_reset_code(user_id: int, code: str) -> str:
    return hmac.new(
        settings.jwt_secret_key.encode("utf-8"),
        f"{user_id}:{code}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

# M-04 修复：时序攻击防护的 dummy bcrypt 哈希改为懒加载。
# 原实现在模块加载时调用 get_password_hash（内部 bcrypt.gensalt 较慢），
# 导致应用启动变慢。懒加载将开销推迟到首次登录（用户不存在路径）时。
_DUMMY_PASSWORD_HASH: str | None = None


async def _get_dummy_password_hash_async() -> str:
    """懒加载时序攻击防护的 dummy bcrypt 哈希 (异步).

    PERF-2026-10-06: 首次调用会执行一次 bcrypt.gensalt + hashpw（约 200–300ms），
    走线程池，避免用户不存在路径反而阻塞事件循环。
    """
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = await get_password_hash_async(
            "dummy-password-for-timing-protection"
        )
    return _DUMMY_PASSWORD_HASH


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.email_service = EmailService()

    async def register(
        self, payload: RegisterRequest, tenant_id: int | None = None
    ) -> dict:
        # REVIEW-2026-11-06 (M-06)：注册必须落到请求租户。login() 已按
        # User.tenant_id 过滤，原 register 不传 tenant_id ⇒ 落到默认租户 1，
        # 非默认租户子域注册的用户随后在同一子域必然登录失败。
        effective_tenant_id = tenant_id or DEFAULT_TENANT_ID
        # PII 加密：使用 email_hash 盲索引进行唯一性检查（密文不可直接比较）
        # RES-P1-014：查询用 blind_index_candidates 兼容未迁移的存量哈希，
        # 写入用 compute_blind_index（归一化值），保证新数据统一。
        email_hash = compute_blind_index(payload.email, "email")
        stmt = (
            select(User)
            .options(load_only(User.id, User.username, User.email_hash))
            .where(
                and_(
                    (User.username == payload.username)
                    | (User.email_hash.in_(blind_index_candidates(payload.email, "email"))),
                    User.tenant_id == effective_tenant_id,
                )
            )
        )
        exists_user = (await self.db.execute(stmt)).scalar_one_or_none()
        if exists_user:
            raise ValueError("用户名或邮箱已存在")

        user = User(
            username=payload.username,
            email=payload.email,
            email_hash=email_hash,
            password_hash=await get_password_hash_async(payload.password),
            role=USER_ROLE_USER,  # SEC-001 修复：强制注册用户为 user 角色，咨询师账号需管理员创建
            status="active",
            tenant_id=effective_tenant_id,
        )
        self.db.add(user)
        await self.db.flush()

        profile = UserProfile(user_id=user.id, nickname=payload.username)
        self.db.add(profile)
        try:
            await self.db.commit()
        except IntegrityError:
            # 并发注册竞态：前置检查通过但 commit 时唯一约束冲突
            await self.db.rollback()
            raise ValueError("用户名或邮箱已存在")

        return {"id": user.id, "username": user.username, "role": user.role}

    async def login(self, payload: LoginRequest, tenant_id: int | None = None) -> dict:
        """登录（AUDIT-2026-10-06：按请求租户隔离）。

        Args:
            payload: 登录请求
            tenant_id: 当前请求解析出的租户 ID（由路由从 request.state 传入）。
                None 视为默认租户，保证单租户部署/既有调用不受影响。
        """
        base_stmt = (
            select(User)
            # AUDIT-2026-10-06: tenant_id 必须显式 load_only —— 否则访问
            # user.tenant_id 会触发惰性加载，在 async 上下文抛 MissingGreenlet。
            .options(
                load_only(
                    User.id,
                    User.username,
                    User.password_hash,
                    User.role,
                    User.status,
                    User.tenant_id,
                    User.email,
                    User.token_version,
                    User.must_change_password,
                )
            )
            # AUDIT-2026-10-06 (P0-1): 登录必须绑定请求租户。
            # 原实现按 username 全局查 —— 租户 A 的用户可以在租户 B 的
            # 上下文里登录成功并拿到有效 JWT（ADR-001 要求的租户隔离在
            # 认证入口完全缺失）。tenant_id=None 时回退默认租户，
            # 保证单租户部署与既有 API 行为不变。
            .where(
                User.tenant_id
                == (tenant_id if tenant_id is not None else DEFAULT_TENANT_ID)
            )
        )
        user = None
        # 登录框同时接受用户名与邮箱；含 @ 时邮箱优先，避免用户名恰好
        # 等于他人邮箱时把邮箱主人的登录遮住。
        if "@" in payload.username:
            user = (
                await self.db.execute(
                    base_stmt.where(
                        User.email_hash.in_(
                            blind_index_candidates(payload.username, "email")
                        )
                    )
                )
            ).scalar_one_or_none()
        if user is None:
            user = (
                await self.db.execute(
                    base_stmt.where(User.username == payload.username)
                )
            ).scalar_one_or_none()
        if not user:
            # 时序攻击防护：用户不存在时仍执行一次 bcrypt 验证，消耗相同时间
            await verify_password_async(payload.password, await _get_dummy_password_hash_async())
            raise ValueError("用户名或密码错误")
        if not await verify_password_async(payload.password, user.password_hash):
            raise ValueError("用户名或密码错误")
        if user.status != "active":
            raise ValueError("用户已被禁用")

        # REV-2026-10-20 (S7)：租户封禁必须在登录入口生效。
        # 放在密码校验之后：已证明身份的主体才能得知"租户已暂停"，
        # 不给未认证者提供租户状态探测 oracle。
        from app.core.tenant_status import is_tenant_suspended

        if await is_tenant_suspended(
            self.db, user.tenant_id or DEFAULT_TENANT_ID
        ):
            logger.warning(
                "Login rejected for suspended tenant: tenant_id=%s user_id=%s",
                user.tenant_id,
                user.id,
            )
            raise ValueError("租户已暂停，请联系平台管理员")

        # tenant_id 进 JWT：下游 get_current_user 用它比对"token 签发时的租户"
        # 与"用户当前租户"，使跨租户迁移/改租户立即生效，不必等 token 过期。
        claims = {
            "sub": str(user.id),
            "role": user.role,
            "tenant_id": user.tenant_id or DEFAULT_TENANT_ID,
            "ver": user.token_version or 0,
        }
        access_token = create_access_token(claims)
        refresh_jti = uuid4().hex
        refresh_token = create_refresh_token(claims, jti=refresh_jti)

        expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(
            days=settings.refresh_token_expire_days
        )
        self.db.add(
            RefreshTokenSession(
                user_id=user.id,
                jti=refresh_jti,
                expires_at=expires_at,
            )
        )
        # R06：登录成功才写最近登录时间。放在全部校验（密码/status/租户暂停）之后、
        # commit 之前，与 RefreshTokenSession 同事务——失败路径与 refresh 流程
        # 都不会到达这里，因此不会产生"失败登录刷新 last_login_at"的假象。
        # 口径与 created_at/updated_at 一致：naive UTC。
        # 用显式 UPDATE 而不是对象赋值：本查询是 load_only，未加载列的赋值语义
        # 依赖 ORM 状态，显式 UPDATE 更直接且不会触发额外加载。
        await self.db.execute(
            update(User)
            .where(User.id == user.id)
            .values(last_login_at=datetime.now(timezone.utc).replace(tzinfo=None))
            .execution_options(synchronize_session=False)
        )
        await self.db.commit()

        profile_stmt = (
            select(UserProfile)
            .options(load_only(UserProfile.user_id, UserProfile.nickname))
            .where(UserProfile.user_id == user.id)
        )
        profile = (await self.db.execute(profile_stmt)).scalar_one_or_none()

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",  # nosec  OAuth 响应字段 token_type='bearer', 协议固定值, 非凭据。
            "user": {
                "id": user.id,
                "username": user.username,
                "role": user.role,
                "nickname": (profile.nickname if profile and profile.nickname else user.username),
                "email": user.email,
                "must_change_password": bool(user.must_change_password),
            },
        }

    async def refresh(self, refresh_token_value: str) -> dict:
        """刷新 access/refresh token（OPT-R4：自 api/v1/auth.py 下沉）。

        校验链路：decode → type/jti 完整性 → 用户状态 → session 登记 →
        未撤销 → 未过期 → 原子轮换（C-06 修复的 TOCTOU 防护）→ 签发新对。

        失败统一抛 ``ValueError``（消息与原 API 层 401 detail 一致），
        由调用方转换为 HTTPException，保持对外契约不变。

        Returns:
            {"access_token", "refresh_token", "token_type"}（已 commit）
        """

        def _to_utc_naive(dt: datetime) -> datetime:
            if dt.tzinfo is None:
                return dt
            return dt.astimezone(timezone.utc).replace(tzinfo=None)

        try:
            token_data = decode_token(refresh_token_value)
            sub = token_data.get("sub")
            user_id = int(sub) if sub is not None else None
        except (PyJWTError, ValueError, TypeError) as exc:
            raise ValueError("无效或已过期的Refresh Token") from exc

        if token_data.get("type") != "refresh":
            raise ValueError("无效的Refresh Token类型")
        jti = token_data.get("jti")
        if user_id is None or not jti:
            raise ValueError("Refresh Token缺少必要信息")

        user = await self.db.get(User, user_id)
        if not user or user.status != "active":
            raise ValueError("用户不存在或已被禁用")
        token_version = token_data.get("ver", 0)
        if (
            not isinstance(token_version, int)
            or isinstance(token_version, bool)
            or token_version != (user.token_version or 0)
        ):
            raise ValueError("登录状态已失效，请重新登录")

        # REV-2026-10-20 (S7)：暂停租户不得通过刷新续命。
        # 没有这一层，封禁后 refresh_token 仍可换出新 access token，
        # 最长 7 天都"封不住"。
        from app.core.tenant_status import is_tenant_suspended

        if await is_tenant_suspended(
            self.db, user.tenant_id or DEFAULT_TENANT_ID
        ):
            logger.warning(
                "Refresh rejected for suspended tenant: tenant_id=%s user_id=%s",
                user.tenant_id,
                user.id,
            )
            raise ValueError("租户已暂停，请联系平台管理员")

        stmt = select(RefreshTokenSession).where(RefreshTokenSession.jti == jti)
        token_session = (await self.db.execute(stmt)).scalar_one_or_none()
        if token_session is None or token_session.user_id != user.id:
            raise ValueError("Refresh Token未登记或已失效")
        if token_session.revoked_at is not None:
            raise ValueError("Refresh Token已被撤销")
        now_naive = _to_utc_naive(datetime.now(timezone.utc))
        expires_at_naive = _to_utc_naive(token_session.expires_at)
        if expires_at_naive <= now_naive:
            raise ValueError("Refresh Token已过期")

        new_jti = uuid4().hex
        # C-06 修复：使用原子 UPDATE 防止 TOCTOU 竞态导致的 Refresh Token 重放攻击
        # 仅当 revoked_at IS NULL 时才更新，根据 rowcount 判断是否成功
        revoke_result = await self.db.execute(
            update(RefreshTokenSession)
            .where(
                RefreshTokenSession.jti == jti,
                RefreshTokenSession.revoked_at.is_(None),
            )
            .values(revoked_at=now_naive, replaced_by_jti=new_jti)
        )
        if revoke_result.rowcount == 0:
            # H-03 修复：token 不存在或已被撤销（可能被并发请求抢先使用）。
            # 此为预期行为：原子 UPDATE 保证同一 refresh token 仅能被消费一次，
            # 并发场景下仅一个请求成功，其余请求会落到此分支。
            raise ValueError("登录凭证已被使用或失效，请重新登录")

        expires_at = now_naive + timedelta(days=settings.refresh_token_expire_days)
        self.db.add(
            RefreshTokenSession(
                user_id=user.id,
                jti=new_jti,
                expires_at=expires_at,
            )
        )

        # 轮换出的新 token 同样带租户声明（取用户当前租户，而非旧 token 里的值，
        # 这样跨租户迁移在下次刷新时即生效）。
        claims = {
            "sub": str(user.id),
            "role": user.role,
            "tenant_id": user.tenant_id or DEFAULT_TENANT_ID,
            "ver": user.token_version or 0,
        }
        new_access = create_access_token(claims)
        new_refresh = create_refresh_token(claims, jti=new_jti)
        await self.db.commit()

        return {
            "access_token": new_access,
            "refresh_token": new_refresh,
            "token_type": "bearer",  # nosec  OAuth 响应字段 token_type='bearer', 协议固定值, 非凭据。
        }

    async def change_password(
        self,
        user_id: int,
        payload: ChangePasswordRequest,
        access_token_jti: str | None = None,
        access_token_exp: int | None = None,
    ) -> None:
        user = await self.db.get(User, user_id)
        if user is None:
            raise ValueError("用户不存在")
        try:
            password_valid = await verify_password_async(payload.old_password, user.password_hash)
        except Exception:
            # P1-E 修复：记录密码验证异常，防止服务端异常（如 bcrypt 库问题）被静默视为密码错误
            logger.warning("Password verification failed for user %s", user_id, exc_info=True)
            password_valid = False
        if not password_valid:
            raise ValueError("当前密码错误")
        user.password_hash = await get_password_hash_async(payload.new_password)
        user.must_change_password = False
        # 自助改密同样递增版本，使其他设备上尚未进入 blocklist 的 access token 失效。
        await self.invalidate_user_sessions(user)
        # P1-SEC-002：所有 refresh token 已由上面的统一入口撤销。
        # SEC-FIX (P2-4): 改密后同时撤销当前 access token——原实现 access token
        # 最长 2h 内仍有效, 攻击者 (窃取 access token) 可在改密后继续访问。
        # 复用已有 jti blocklist 机制, 撤销失败仅记录告警 (Redis 故障时
        # 其余会话已被强制下线, 风险窗口可控).
        if access_token_jti and access_token_exp:
            from app.core.token_blocklist import revoke_token

            now_ts = int(datetime.now(timezone.utc).timestamp())
            revoked = await revoke_token(access_token_jti, ttl=max(1, access_token_exp - now_ts))
            if not revoked:
                logger.error(
                    "change_password: access token revocation failed (jti=%s)",
                    access_token_jti[:12],
                )
        await self.db.commit()
        await self.notify_sessions_revoked(user_id)

    async def request_password_reset(self, email: str) -> None:
        # PII 加密：使用 email_hash 盲索引查询（密文不可直接比较）
        # RES-P1-014：兼容未迁移的存量哈希，用候选集查询
        stmt = select(User).where(
            User.email_hash.in_(blind_index_candidates(email, "email"))
        )
        user = (await self.db.execute(stmt)).scalar_one_or_none()
        if user is None:
            # 为了防止邮箱枚举，即使邮箱不存在也返回成功
            return

        # ROUND_17 T2：找回密码入口同样受租户封禁约束。
        # 静默返回（与"邮箱不存在"同形）避免泄露租户状态；兑换端
        # reset_password 另有一道校验，形成双保险。
        from app.core.tenant_status import is_tenant_suspended

        if await is_tenant_suspended(
            self.db, user.tenant_id or DEFAULT_TENANT_ID
        ):
            logger.warning(
                "Password reset request suppressed for suspended tenant: "
                "tenant_id=%s user_id=%s",
                user.tenant_id,
                user.id,
            )
            return

        # 验证码只通过邮件发送，绝不通过 API 响应返回；服务端仅存 HMAC 摘要
        code = _generate_password_reset_code()
        ttl_seconds = max(1, settings.password_reset_code_expire_minutes) * 60
        expire_at = time.time() + ttl_seconds
        from app.core.cache import CacheUnavailableError, cache_set

        try:
            await cache_set(
                f"pwdreset:code:{user.id}",
                {
                    "digest": _hash_password_reset_code(user.id, code),
                    "attempts": 0,
                    "exp": expire_at,
                },
                ttl=ttl_seconds,
                strict=True,
            )
        except CacheUnavailableError as exc:
            logger.error(
                "Password reset code storage unavailable: user_id=%s", user.id
            )
            raise ValueError("密码重置服务暂时不可用，请稍后重试") from exc

        await self.email_service.send_password_reset_code_email(
            email, code, ttl_seconds // 60
        )

    async def reset_password(self, payload: ResetPasswordRequest) -> None:
        if payload.reset_token:
            await self._reset_password_with_token(payload)
            return
        await self._reset_password_with_code(payload)

    async def _reset_password_with_token(
        self, payload: ResetPasswordRequest
    ) -> None:
        from app.core.security import decode_token

        try:
            token_data = decode_token(payload.reset_token or "")
            if token_data.get("type") != "password_reset":
                raise ValueError("无效的重置令牌类型")
            sub = token_data.get("sub")
            if sub is None:
                raise ValueError("重置令牌缺少主体信息")
            user_id = int(sub)
        except (PyJWTError, ValueError, TypeError) as exc:
            raise ValueError("无效或已过期的重置令牌") from exc

        # P0-FIX-2026-10-11: 重置令牌必须**一次性核销**。
        #
        # 原实现只校验签名与 exp，令牌在其有效期内（默认 30 分钟）可**无限次**
        # 重置。后果不只是"多改一次密码"：
        #   * 攻击者截获一封重置邮件（旧邮件、邮箱历史记录、日志里的明文 URL）
        #     后，可在受害者已改密之后**再次**用它把密码改回攻击者已知值 —— 这是
        #     典型的「重置令牌重放 → 账号接管」链路；
        #   * 受害者改密成功后，令牌仍在有效期内，任何拿到链接的人都能登入。
        #
        # 实现：复用已有的 token_blocklist（jti 级别撤销），与 logout /
        # change_password 同一套基础设施，不引入新表新依赖。
        jti = token_data.get("jti")
        exp = token_data.get("exp")
        if not jti or not exp:
            raise ValueError("重置令牌缺少必要信息")

        from app.core.cache import CacheUnavailableError
        from app.core.token_blocklist import is_token_revoked, revoke_token

        try:
            already_used = await is_token_revoked(jti)
        except CacheUnavailableError as exc:
            # 失败关闭：撤销状态查不到时**拒绝**重置，而不是放行。
            # 宁可让用户重新申请一次，也不能在此处静默降级为「令牌可重放」。
            raise ValueError("重置服务暂时不可用，请稍后重试") from exc
        if already_used:
            raise ValueError("重置令牌已被使用，请重新申请")

        # 先核销再改密：并发提交的两个请求里，第二个会在上面的检查处被拒。
        # 若核销成功但后续步骤失败，用户需重新申请——这是刻意的取舍，
        # 方向是「宁可少一次可用令牌，绝不多一次重放机会」。
        now_ts = int(datetime.now(timezone.utc).timestamp())
        if not await revoke_token(jti, ttl=max(1, int(exp) - now_ts)):
            logger.error(
                "reset_password: 重置令牌核销失败 (jti=%s)，令牌在有效期内仍可能被重放",
                jti[:12],
            )

        user = await self.db.get(User, user_id)
        # P0-D1 修复：email 已通过 EncryptedString 加密存储，密文具有随机性（Fernet IV），
        # 直接比较密文永远不相等，导致密码重置流程失效。
        # 改用盲索引（HMAC-SHA256）比较，盲索引是确定性的，可用于等值查询。
        from app.core.pii_crypto import blind_index_candidates

        # RES-P1-014：兼容未迁移的存量哈希（迁移完成后候选集退化为单值）
        if user is None or user.email_hash not in blind_index_candidates(
            payload.email, "email"
        ):
            raise ValueError("用户信息不匹配")

        # ROUND_17 T2：暂停租户不得兑换重置令牌改密。
        # 放在令牌/邮箱都核验之后：持有效链接的主体才能得知租户状态。
        from app.core.tenant_status import is_tenant_suspended

        if await is_tenant_suspended(
            self.db, user.tenant_id or DEFAULT_TENANT_ID
        ):
            logger.warning(
                "Password reset rejected for suspended tenant: tenant_id=%s user_id=%s",
                user.tenant_id,
                user.id,
            )
            raise ValueError("租户已暂停，请联系平台管理员")

        user.password_hash = await get_password_hash_async(payload.new_password)
        user.must_change_password = False
        # P1-SEC-003：密码重置后撤销所有会话，并递增版本使旧 access token 失效。
        await self.invalidate_user_sessions(user)
        await self.db.commit()
        await self.notify_sessions_revoked(user.id)

    async def _reset_password_with_code(
        self, payload: ResetPasswordRequest
    ) -> None:
        code = (payload.verification_code or "").strip()
        if not code:
            raise ValueError("请输入验证码")

        from app.core.cache import CacheUnavailableError, cache_get, cache_set
        from app.core.pii_crypto import blind_index_candidates

        stmt = select(User).where(
            User.email_hash.in_(blind_index_candidates(payload.email, "email"))
        )
        user = (await self.db.execute(stmt)).scalar_one_or_none()
        # 邮箱不存在与验证码错误返回同一文案，避免账号枚举
        if user is None:
            raise ValueError("验证码无效或已过期")

        now = time.time()
        code_key = f"pwdreset:code:{user.id}"
        fail_key = f"pwdreset:fail:{user.id}"
        try:
            record = await cache_get(code_key, strict=True)
            fail_record = await cache_get(fail_key, strict=True)
        except CacheUnavailableError as exc:
            raise ValueError("密码重置服务暂时不可用，请稍后重试") from exc

        if not isinstance(fail_record, dict):
            fail_record = None
        fail_count = int((fail_record or {}).get("count", 0))
        if fail_count >= _RESET_CODE_MAX_FAILURES_PER_HOUR:
            raise ValueError("验证码尝试次数过多，请稍后再试")

        if not isinstance(record, dict) or record.get("used"):
            raise ValueError("验证码无效或已过期")

        expected = _hash_password_reset_code(user.id, code)
        if not hmac.compare_digest(str(record.get("digest", "")), expected):
            await self._record_reset_code_failure(
                code_key, fail_key, record, fail_record, now
            )
            raise ValueError("验证码无效或已过期")

        expire_at = float(record.get("exp", now + 60))
        fail_exp = float(
            (fail_record or {}).get("exp", now + _RESET_FAILURE_WINDOW_SECONDS)
        )
        try:
            # 先核销再改密：验证码只允许成功使用一次
            await cache_set(
                code_key,
                {"used": True, "exp": expire_at},
                ttl=max(1, int(expire_at - now)),
                strict=True,
            )
            await cache_set(
                fail_key,
                {"count": 0, "exp": fail_exp},
                ttl=max(1, int(fail_exp - now)),
                strict=True,
            )
        except CacheUnavailableError as exc:
            raise ValueError("密码重置服务暂时不可用，请稍后重试") from exc

        from app.core.tenant_status import is_tenant_suspended

        if await is_tenant_suspended(
            self.db, user.tenant_id or DEFAULT_TENANT_ID
        ):
            logger.warning(
                "Password reset rejected for suspended tenant: tenant_id=%s user_id=%s",
                user.tenant_id,
                user.id,
            )
            raise ValueError("租户已暂停，请联系平台管理员")

        user.password_hash = await get_password_hash_async(payload.new_password)
        user.must_change_password = False
        await self.invalidate_user_sessions(user)
        await self.db.commit()
        await self.notify_sessions_revoked(user.id)

    async def _record_reset_code_failure(
        self,
        code_key: str,
        fail_key: str,
        record: dict,
        fail_record: dict | None,
        now: float,
    ) -> None:
        from app.core.cache import CacheUnavailableError, cache_set

        attempts = int(record.get("attempts", 0)) + 1
        expire_at = float(record.get("exp", now + 60))
        fail_exp = float(
            (fail_record or {}).get("exp", now + _RESET_FAILURE_WINDOW_SECONDS)
        )
        fail_count = int((fail_record or {}).get("count", 0)) + 1
        updated = (
            {"used": True, "exp": expire_at}
            if attempts >= _RESET_CODE_MAX_ATTEMPTS
            else {**record, "attempts": attempts}
        )
        try:
            await cache_set(
                code_key,
                updated,
                ttl=max(1, int(expire_at - now)),
                strict=True,
            )
            await cache_set(
                fail_key,
                {"count": fail_count, "exp": fail_exp},
                ttl=max(1, int(fail_exp - now)),
                strict=True,
            )
        except CacheUnavailableError:
            logger.error(
                "Password reset attempt accounting unavailable: code_key=%s",
                code_key,
            )

    async def logout(
        self,
        user_id: int,
        refresh_token: str | None = None,
        access_token_jti: str | None = None,
        access_token_exp: int | None = None,
    ) -> dict:
        """撤销用户的refresh token会话。如果提供refresh_token，只撤销该token；
        否则撤销该用户所有未过期的refresh token。

        SEC-P1-001: 同时撤销 access_token (通过 jti 加入 blocklist)。
        """
        from app.core.security import decode_token

        revoked_count = 0

        # SEC-P1-001: 撤销 access_token (jti 加入 blocklist)
        if access_token_jti and access_token_exp:
            from app.core.token_blocklist import revoke_token

            now = datetime.now(timezone.utc)
            ttl = max(1, access_token_exp - int(now.timestamp()))
            # SEC-FIX (H1): 撤销失败 (Redis 不可用) 时记录告警日志, 避免静默假装成功
            revoked = await revoke_token(access_token_jti, ttl=ttl)
            if not revoked:
                logger.error(
                    "logout: access_token revocation failed (jti=%s), " "token may remain valid until exp",
                    access_token_jti[:12],
                )

        if refresh_token:
            try:
                token_data = decode_token(refresh_token)
                if token_data.get("type") != "refresh":
                    raise ValueError("无效的Refresh Token类型")
                jti = token_data.get("jti")
                if not jti:
                    raise ValueError("Refresh Token缺少必要信息")

                stmt = select(RefreshTokenSession).where(
                    RefreshTokenSession.jti == jti,
                    RefreshTokenSession.user_id == user_id,
                )
                token_session = (await self.db.execute(stmt)).scalar_one_or_none()
                if token_session is None:
                    raise ValueError("Refresh Token未登记或已失效")
                if token_session.revoked_at is None:
                    token_session.revoked_at = datetime.now(timezone.utc).replace(tzinfo=None)
                revoked_count = 1
            except (PyJWTError, ValueError, TypeError):
                # SEC-FIX (P2-4): refresh token 无效/未登记时不再整体失败——
                # 攻击者可用"有效 access + 篡改 refresh"阻断正常登出 (access 已
                # 撤销但用户收到 400, 且其余 refresh 会话全部保留)。
                # 降级为撤销该用户全部 refresh 会话。
                logger.warning(
                    "logout: refresh_token invalid (user_id=%s), " "falling back to revoke all refresh sessions",
                    user_id,
                )
                revoked_count = await self._revoke_all_user_refresh_tokens(user_id)
        else:
            revoked_count = await self._revoke_all_user_refresh_tokens(user_id)

        await self.db.commit()
        return {"revoked_count": revoked_count}

    async def invalidate_user_sessions(self, user: User) -> int:
        """递增 JWT 版本并撤销全部 refresh session。

        用于停用、角色调整、管理员重置密码及自助改密。版本检查让尚未加入
        jti blocklist 的 access token 也立即失效；refresh session 撤销则封住
        长效令牌轮换旁路。调用方负责 commit，并可在同一事务写审计。
        """
        user.token_version = (user.token_version or 0) + 1
        return await self._revoke_all_user_refresh_tokens(user.id)

    @staticmethod
    async def notify_sessions_revoked(user_id: int) -> None:
        """提交后关闭既有 WebSocket；通知失败不影响数据库撤销结果。"""
        try:
            from app.core.ws import ws_manager

            await ws_manager.revoke_user_connections(user_id)
        except Exception:
            logger.warning("Failed to publish WebSocket session revocation user_id=%s", user_id, exc_info=True)

    async def _revoke_all_user_refresh_tokens(self, user_id: int) -> int:
        """撤销指定用户所有未过期的 refresh token 会话。

        注意：调用方负责 commit。
        """
        stmt = select(RefreshTokenSession).where(
            RefreshTokenSession.user_id == user_id,
            RefreshTokenSession.revoked_at.is_(None),
        )
        sessions = (await self.db.execute(stmt)).scalars().all()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for session in sessions:
            session.revoked_at = now
        return len(sessions)

    async def get_profile(self, user_id: int) -> dict:
        """返回当前用户本人资料（含邮箱），供设置页刷新后回填。"""
        user = await self.db.get(User, user_id)
        if user is None:
            raise ValueError("用户不存在")

        profile = (
            await self.db.execute(
                select(UserProfile)
                .options(load_only(UserProfile.nickname))
                .where(UserProfile.user_id == user_id)
            )
        ).scalar_one_or_none()

        return {
            "id": user.id,
            "username": user.username,
            "role": user.role,
            "nickname": profile.nickname if profile and profile.nickname else user.username,
            "email": user.email,
            "must_change_password": bool(user.must_change_password),
        }

    async def update_profile(self, user_id: int, payload: UpdateProfileRequest) -> dict:
        user = await self.db.get(User, user_id)
        if user is None:
            raise ValueError("用户不存在")

        # 先完成所有冲突检查（email 唯一性），再创建/修改 session 中的对象，
        # 避免冲突抛异常时 profile 已入 session 造成脏数据
        new_email_hash = None
        if payload.email is not None:
            # PII 加密：使用 email_hash 盲索引检查唯一性
            new_email_hash = compute_blind_index(payload.email, "email")
            stmt = select(User).where(
                User.email_hash.in_(blind_index_candidates(payload.email, "email")),
                User.id != user_id,
            )
            existing = (await self.db.execute(stmt)).scalar_one_or_none()
            if existing is not None:
                raise ValueError("邮箱已存在")

        stmt = select(UserProfile).where(UserProfile.user_id == user_id)
        profile = (await self.db.execute(stmt)).scalar_one_or_none()

        # M-09 修复：当 profile 不存在时，无论是否更新 nickname 都创建 Profile
        # 避免仅更新邮箱时返回 nickname=None
        if profile is None:
            # 若未提供 nickname，使用用户名作为默认 nickname
            default_nickname = payload.nickname if payload.nickname is not None else user.username
            profile = UserProfile(user_id=user_id, nickname=default_nickname)
            self.db.add(profile)
        elif payload.nickname is not None:
            profile.nickname = payload.nickname

        if payload.email is not None:
            user.email = payload.email
            user.email_hash = new_email_hash

        try:
            await self.db.commit()
        except IntegrityError:
            # SEC-FIX (P3): 并发创建 profile / 邮箱盲索引并发冲突时优雅降级
            # (与 register 的竞态处理风格一致), 不再以 500 暴露
            await self.db.rollback()
            raise ValueError("邮箱已存在") from None

        return {
            "id": user.id,
            "username": user.username,
            "role": user.role,
            "nickname": profile.nickname if profile else payload.nickname,
            "email": user.email,
            "must_change_password": bool(user.must_change_password),
        }
