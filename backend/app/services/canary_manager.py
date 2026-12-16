from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.monitoring import CanaryRecord, CanaryStatus
from app.services.observability_service import observability_collector

logger = logging.getLogger(__name__)


@dataclass
class TrafficDecision:
    """Traffic routing decision result."""

    use_canary: bool
    canary_version: str | None
    stable_version: str
    reason: str


@dataclass
class RollbackThresholds:
    """Auto-rollback thresholds."""

    max_fallback_rate: float = 0.05
    max_drift_alerts_per_hour: int = 10
    max_avg_latency_ms: float = 500.0


class CanaryManager:
    """Manages canary deployments with traffic splitting and auto-rollback.

    Features:
    - Stable hash-based traffic allocation (sha256(user_id)[0:8] % 100)
    - Dynamic configuration via database (no restart required)
    - Version routing decisions
    - Auto-rollback based on thresholds
    """

    DEFAULT_TRAFFIC_PERCENTAGES = [1, 5, 25, 50, 100]

    def __init__(self) -> None:
        # S4 性能：route_prefix -> (写入时间, 活跃金丝雀或 None)。
        # 原实现声明了 _cache/_cache_timestamp/_cache_ttl 却从未读写，
        # 导致每次 predict_fusion 都要开 session 查一次 canary_records。
        self._cache: dict[str, tuple[datetime, CanaryRecord | None]] = {}
        self._cache_timestamp: datetime | None = None
        self._cache_ttl = timedelta(seconds=10)

    @staticmethod
    def _cache_key(route_prefix: str | None) -> str:
        return route_prefix if route_prefix is not None else "__global__"

    def invalidate_cache(self) -> None:
        """S4 性能：金丝雀配置发生变更后清空本地读缓存。

        任一生命周期写操作（启动/调流量/暂停/恢复/回滚/完成）都必须调用；
        跨进程变更由 10s TTL 兜底。
        """
        self._cache.clear()
        self._cache_timestamp = datetime.now(timezone.utc)

    def _read_cache(
        self, route_prefix: str | None
    ) -> tuple[bool, CanaryRecord | None]:
        entry = self._cache.get(self._cache_key(route_prefix))
        if entry is None:
            return False, None
        cached_at, record = entry
        if datetime.now(timezone.utc) - cached_at > self._cache_ttl:
            self._cache.pop(self._cache_key(route_prefix), None)
            return False, None
        return True, record

    def _write_cache(
        self, route_prefix: str | None, record: CanaryRecord | None
    ) -> None:
        self._cache[self._cache_key(route_prefix)] = (
            datetime.now(timezone.utc),
            record,
        )

    def _decision_for(
        self, canary: CanaryRecord | None, user_id: int | str, stable_version: str
    ) -> TrafficDecision:
        if not canary:
            return TrafficDecision(
                use_canary=False,
                canary_version=None,
                stable_version=stable_version,
                reason="no_active_canary",
            )

        if canary.status != CanaryStatus.RUNNING:
            return TrafficDecision(
                use_canary=False,
                canary_version=canary.version,
                stable_version=stable_version,
                reason=f"canary_status_{canary.status}",
            )

        is_canary = self.is_canary_user(user_id, canary.traffic_percent)

        if is_canary:
            return TrafficDecision(
                use_canary=True,
                canary_version=canary.version,
                stable_version=stable_version,
                reason=f"canary_traffic_{canary.traffic_percent}%",
            )

        return TrafficDecision(
            use_canary=False,
            canary_version=canary.version,
            stable_version=stable_version,
            reason="stable_traffic",
        )

    def try_get_cached_decision(
        self, user_id: int | str, stable_version: str, route_prefix: str | None = None
    ) -> tuple[bool, TrafficDecision | None]:
        """S4 性能：缓存命中时直接给出路由决策，调用方可跳过 DB session 创建。

        Returns:
            (hit, decision)；hit=False 表示需要回源查询数据库。
        """
        hit, canary = self._read_cache(route_prefix)
        if not hit:
            return False, None
        return True, self._decision_for(canary, user_id, stable_version)

    def _hash_user_id(self, user_id: int | str) -> int:
        """Compute stable hash for user_id.

        ISS-001/ISS-012 修复：使用 sha256 替代 md5，消除 Bandit High 告警。
        sha256(user_id)[0:8] % 100 保持一致的流量分配语义。
        """
        digest = hashlib.sha256(str(user_id).encode()).hexdigest()[:8]
        return int(digest, 16) % 100

    def is_canary_user(self, user_id: int | str, traffic_percent: int) -> bool:
        """Determine if a user should be routed to canary version.

        Args:
            user_id: User identifier.
            traffic_percent: Percentage of traffic to route to canary (0-100).

        Returns:
            True if user should use canary version.
        """
        if traffic_percent <= 0:
            return False
        if traffic_percent >= 100:
            return True
        user_hash = self._hash_user_id(user_id)
        return user_hash < traffic_percent

    async def get_active_canary(
        self, db_session: AsyncSession, route_prefix: str | None = None
    ) -> CanaryRecord | None:
        """Get currently active canary record.

        STAB-P2-006: 支持 route_prefix 过滤.
        - route_prefix=None: 返回 route_prefix IS NULL 的活跃金丝雀 (全局, 向后兼容)
        - route_prefix="/api/v1/reports": 优先返回 route_prefix="/api/v1/reports" 的金丝雀;
          如果没有, 回退到 route_prefix IS NULL 的全局金丝雀.

        Args:
            db_session: Database session.
            route_prefix: 路由前缀过滤 (None=全局).

        Returns:
            Active canary record or None.
        """
        # S4 性能：10s 进程内读缓存（写路径全部主动失效），热路径不再每次查库。
        hit, cached = self._read_cache(route_prefix)
        if hit:
            return cached

        if route_prefix is None:
            # 全局查询: 仅匹配 route_prefix IS NULL (向后兼容)
            # P0 修复: 补 .limit(1) + started_at.desc(), id.desc() 确定性排序。
            # 旧实现无 limit 却用 scalar_one_or_none(), 一旦并发/历史数据留下多条
            # RUNNING 就会抛 MultipleResultsFound (fusion 层吞成 warning, API 层 500)。
            result = await db_session.execute(
                select(CanaryRecord)
                .where(
                    CanaryRecord.status == CanaryStatus.RUNNING,
                    CanaryRecord.route_prefix.is_(None),
                )
                .order_by(CanaryRecord.started_at.desc(), CanaryRecord.id.desc())
                .limit(1)
            )
            canary = result.scalars().first()
            self._write_cache(route_prefix, canary)
            return canary

        # STAB-P2-006: 特定路由查询 - 优先匹配 route_prefix, 回退到全局
        # 1. 先查找 route_prefix 精确匹配的活跃金丝雀 (同 P0: limit(1) + 确定性排序)
        result = await db_session.execute(
            select(CanaryRecord)
            .where(
                CanaryRecord.status == CanaryStatus.RUNNING,
                CanaryRecord.route_prefix == route_prefix,
            )
            .order_by(CanaryRecord.started_at.desc(), CanaryRecord.id.desc())
            .limit(1)
        )
        canary = result.scalars().first()
        if canary is not None:
            self._write_cache(route_prefix, canary)
            return canary

        # 2. 回退到全局金丝雀 (route_prefix IS NULL)
        result = await db_session.execute(
            select(CanaryRecord)
            .where(
                CanaryRecord.status == CanaryStatus.RUNNING,
                CanaryRecord.route_prefix.is_(None),
            )
            .order_by(CanaryRecord.started_at.desc(), CanaryRecord.id.desc())
            .limit(1)
        )
        canary = result.scalars().first()
        self._write_cache(route_prefix, canary)
        return canary

    async def decide_version(
        self,
        db_session: AsyncSession,
        user_id: int | str,
        stable_version: str,
        route_prefix: str | None = None,
    ) -> TrafficDecision:
        """Decide which version to use for a user.

        STAB-P2-006: 支持 route_prefix 过滤.
        - route_prefix=None: 仅匹配全局金丝雀 (向后兼容, 模型预测路由)
        - route_prefix="/api/v1/reports": 优先匹配特定路由金丝雀, 回退到全局

        Args:
            db_session: Database session.
            user_id: User identifier.
            stable_version: Current stable version.
            route_prefix: 路由前缀过滤 (None=全局).

        Returns:
            TrafficDecision with routing information.
        """
        canary = await self.get_active_canary(db_session, route_prefix)
        return self._decision_for(canary, user_id, stable_version)

    async def _lock_route_prefix(
        self, db_session: AsyncSession, route_prefix: str | None
    ) -> None:
        """对同一 route_prefix 的金丝雀启动请求取事务级互斥锁 (PostgreSQL).

        P0 修复：start_canary 原本是 check-then-insert, 并发下可产生两条 RUNNING,
        本次禁止新增迁移, 因此用既有 advisory-lock 设施 (同 review_service) 在应用层串行化。
        SQLite 不支持 pg_advisory_xact_lock, 直接跳过 (单连接无并发竞态)。
        锁失败不静默: 记录 error 日志并抛出, 由 API 层返回 5xx, 绝不放行到插入。
        """
        bind = db_session.bind
        if bind is None or bind.dialect.name != "postgresql":
            return
        # 用稳定 hash 代替原始字符串, 避免超长/含中文 route_prefix 影响 advisory lock 参数
        scope_hash = int(
            hashlib.sha256((route_prefix or "__global__").encode()).hexdigest()[:8],
            16,
        )
        try:
            await db_session.execute(
                text("SELECT pg_advisory_xact_lock(2000, :scope)"),
                {"scope": scope_hash},
            )
        except Exception as exc:
            logger.error(
                "获取金丝雀启动 advisory lock 失败 (route_prefix=%s): %s",
                route_prefix,
                exc,
                exc_info=True,
            )
            raise

    async def start_canary(
        self,
        db_session: AsyncSession,
        version: str,
        traffic_percent: int = 1,
        triggered_by: int | None = None,
        thresholds: dict[str, float] | None = None,
        route_prefix: str | None = None,
    ) -> CanaryRecord:
        """Start a new canary deployment.

        STAB-P2-006: 支持 route_prefix 参数, 按路由前缀分流.
        - route_prefix=None: 全局金丝雀 (覆盖所有路由, 向后兼容)
        - route_prefix="/api/v1/reports": 仅覆盖该路由前缀的请求

        同一 route_prefix 仅允许一个活跃金丝雀 (避免冲突).

        Args:
            db_session: Database session.
            version: Canary version.
            traffic_percent: Initial traffic percentage.
            triggered_by: User ID who triggered the canary.
            thresholds: Auto-rollback thresholds.
            route_prefix: 路由前缀分流 (None=全局).

        Returns:
            Created canary record.
        """
        # P0 修复: 并发 start_canary 的 check-then-insert 竞态。
        # 旧实现先查后插、无行锁/唯一约束, 两个并发请求可同时通过检查产生两条 RUNNING
        # (随后 get_active_canary 的 scalar_one_or_none 抛 MultipleResultsFound)。
        # 应用层手段 (本次不新增 alembic 迁移):
        # 1) PostgreSQL: 先取事务级 advisory lock, 同一 route_prefix 的启动请求串行化
        #    (沿用 review_service.create_review_task 的既有做法, namespace=2000);
        # 2) 冲突查询加 with_for_update() 行锁 + limit(1), 在已有 RUNNING 行时串行化。
        # SQLite 不支持 advisory lock / FOR UPDATE, 开发与测试环境退化为单连接串行。
        await self._lock_route_prefix(db_session, route_prefix)

        # Check if there's already a running canary with the same route_prefix
        # STAB-P2-006: 精确匹配 route_prefix, 不使用 get_active_canary (避免回退到全局误判冲突)
        if route_prefix is None:
            conflict_stmt = select(CanaryRecord).where(
                CanaryRecord.status == CanaryStatus.RUNNING,
                CanaryRecord.route_prefix.is_(None),
            )
        else:
            conflict_stmt = select(CanaryRecord).where(
                CanaryRecord.status == CanaryStatus.RUNNING,
                CanaryRecord.route_prefix == route_prefix,
            )
        existing = (
            await db_session.execute(
                conflict_stmt.order_by(
                    CanaryRecord.started_at.desc(), CanaryRecord.id.desc()
                )
                .limit(1)
                .with_for_update()
            )
        ).scalars().first()
        if existing:
            scope_desc = (
                f"route_prefix={route_prefix}"
                if route_prefix is not None
                else "global"
            )
            raise ValueError(
                f"Canary already running for {scope_desc}: {existing.version}"
            )

        default_thresholds = {
            "max_fallback_rate": 0.05,
            "max_drift_alerts_per_hour": 10,
            "max_avg_latency_ms": 500.0,
        }
        if thresholds:
            default_thresholds.update(thresholds)

        canary = CanaryRecord(
            version=version,
            traffic_percent=traffic_percent,
            status=CanaryStatus.RUNNING,
            auto_rollback_thresholds=default_thresholds,
            triggered_by=triggered_by,
            route_prefix=route_prefix,
            # H-Svc-4 修复：DateTime 列为 naive，写入前剥离 tzinfo 避免 aware/naive 混用
            started_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db_session.add(canary)
        # H-4 修复：service 层不调用 commit()，改用 flush() 将更改刷入数据库但不提交事务。
        # 事务边界由调用方（API 层或 auto_rollback_service 的 savepoint）管理。
        await db_session.flush()
        await db_session.refresh(canary)

        observability_collector.record_model_success(
            model_version=version,
            user_id=triggered_by,
            response_summary={
                "event": "canary_started",
                "traffic_percent": traffic_percent,
            },
        )

        logger.info(
            "Canary started: version=%s, traffic=%d%%", version, traffic_percent
        )
        self.invalidate_cache()
        return canary

    async def update_traffic_percent(
        self,
        db_session: AsyncSession,
        canary_id: int,
        new_percent: int,
    ) -> CanaryRecord:
        """Update canary traffic percentage.

        Args:
            db_session: Database session.
            canary_id: Canary record ID.
            new_percent: New traffic percentage.

        Returns:
            Updated canary record.
        """
        result = await db_session.execute(
            select(CanaryRecord).where(CanaryRecord.id == canary_id)
        )
        canary = result.scalar_one_or_none()

        if not canary:
            raise ValueError(f"Canary {canary_id} not found")

        if canary.status not in {CanaryStatus.RUNNING, CanaryStatus.PAUSED}:
            raise ValueError(
                f"Cannot update traffic for canary in status: {canary.status}"
            )

        old_percent = canary.traffic_percent
        canary.traffic_percent = new_percent
        # H-Svc-1 修复：与 start_canary/rollback_canary 保持一致，service 层使用 flush() 而非 commit()
        await db_session.flush()
        await db_session.refresh(canary)

        logger.info(
            "Canary %d traffic updated: %d%% -> %d%%",
            canary_id,
            old_percent,
            new_percent,
        )
        self.invalidate_cache()
        return canary

    async def pause_canary(
        self, db_session: AsyncSession, canary_id: int
    ) -> CanaryRecord:
        """Pause a running canary."""
        result = await db_session.execute(
            select(CanaryRecord).where(CanaryRecord.id == canary_id)
        )
        canary = result.scalar_one_or_none()

        if not canary:
            raise ValueError(f"Canary {canary_id} not found")

        if canary.status != CanaryStatus.RUNNING:
            raise ValueError(f"Cannot pause canary in status: {canary.status}")

        canary.status = CanaryStatus.PAUSED
        # H-Svc-1 修复：service 层使用 flush() 而非 commit()，事务边界由调用方管理
        await db_session.flush()
        await db_session.refresh(canary)

        logger.info("Canary %d paused", canary_id)
        self.invalidate_cache()
        return canary

    async def resume_canary(
        self, db_session: AsyncSession, canary_id: int
    ) -> CanaryRecord:
        """Resume a paused canary."""
        result = await db_session.execute(
            select(CanaryRecord).where(CanaryRecord.id == canary_id)
        )
        canary = result.scalar_one_or_none()

        if not canary:
            raise ValueError(f"Canary {canary_id} not found")

        if canary.status != CanaryStatus.PAUSED:
            raise ValueError(f"Cannot resume canary in status: {canary.status}")

        canary.status = CanaryStatus.RUNNING
        # H-Svc-1 修复：service 层使用 flush() 而非 commit()，事务边界由调用方管理
        await db_session.flush()
        await db_session.refresh(canary)

        logger.info("Canary %d resumed", canary_id)
        self.invalidate_cache()
        return canary

    async def rollback_canary(
        self,
        db_session: AsyncSession,
        canary_id: int,
        reason: str,
    ) -> CanaryRecord:
        """Rollback a canary deployment.

        Args:
            db_session: Database session.
            canary_id: Canary record ID.
            reason: Rollback reason.

        Returns:
            Updated canary record.
        """
        result = await db_session.execute(
            select(CanaryRecord).where(CanaryRecord.id == canary_id)
        )
        canary = result.scalar_one_or_none()

        if not canary:
            raise ValueError(f"Canary {canary_id} not found")

        if canary.status not in {CanaryStatus.RUNNING, CanaryStatus.PAUSED}:
            raise ValueError(f"Cannot rollback canary in status: {canary.status}")

        canary.status = CanaryStatus.ROLLED_BACK
        # H-Svc-4 修复：DateTime 列为 naive，写入前剥离 tzinfo
        canary.ended_at = datetime.now(timezone.utc).replace(tzinfo=None)
        canary.rollback_reason = reason
        # H-4 修复：commit() 会提交最外层事务而非仅释放 savepoint，破坏 auto_rollback_service
        # 的 begin_nested() 隔离。改用 flush() 仅将更改刷入 DB，由调用方管理事务提交。
        await db_session.flush()
        await db_session.refresh(canary)

        observability_collector.record_fallback(
            reason=f"canary_rollback: {reason}",
            model_version=canary.version,
            user_id=canary.triggered_by,
            request_payload={"canary_id": canary_id, "rollback_reason": reason},
            response_summary={
                "canary_id": canary_id,
                "rollback_reason": reason,
            },
        )

        logger.info("Canary %d rolled back: %s", canary_id, reason)
        self.invalidate_cache()
        return canary

    async def complete_canary(
        self, db_session: AsyncSession, canary_id: int
    ) -> CanaryRecord:
        """Complete a successful canary deployment."""
        result = await db_session.execute(
            select(CanaryRecord).where(CanaryRecord.id == canary_id)
        )
        canary = result.scalar_one_or_none()

        if not canary:
            raise ValueError(f"Canary {canary_id} not found")

        if canary.status != CanaryStatus.RUNNING:
            raise ValueError(f"Cannot complete canary in status: {canary.status}")

        canary.status = CanaryStatus.COMPLETED
        # H-Svc-4 修复：DateTime 列为 naive，写入前剥离 tzinfo
        canary.ended_at = datetime.now(timezone.utc).replace(tzinfo=None)
        # H-4 修复：与 rollback_canary 保持一致，service 层使用 flush() 而非 commit()
        await db_session.flush()
        await db_session.refresh(canary)

        logger.info("Canary %d completed successfully", canary_id)
        self.invalidate_cache()
        return canary

    async def check_auto_rollback(
        self,
        db_session: AsyncSession | None,
        canary_id: int,
        metrics: dict[str, float],
    ) -> tuple[bool, str]:
        """Check if auto-rollback should be triggered.

        Args:
            db_session: Database session.
            canary_id: Canary record ID.
            metrics: Current metrics (fallback_rate, drift_alerts_per_hour, avg_latency_ms).

        Returns:
            Tuple of (should_rollback, reason).
        """
        # M20 修复：统一为 async def，确保始终返回 tuple[bool, str] 而非协程对象
        if db_session is None:
            return self._evaluate_rollback_metrics({}, metrics)

        result = await db_session.execute(
            select(CanaryRecord).where(CanaryRecord.id == canary_id)
        )
        canary = result.scalar_one_or_none()

        if not canary or canary.status != CanaryStatus.RUNNING:
            return False, "canary_not_running"

        thresholds = canary.auto_rollback_thresholds or {}
        return self._evaluate_rollback_metrics(thresholds, metrics)

    def _evaluate_rollback_metrics(
        self,
        thresholds: dict[str, float],
        metrics: dict[str, float],
    ) -> tuple[bool, str]:
        """Evaluate rollback thresholds without requiring database access."""
        if "fallback_rate" in metrics:
            max_rate = thresholds.get("max_fallback_rate", 0.05)
            if metrics["fallback_rate"] > max_rate:
                return (
                    True,
                    f"fallback_rate {metrics['fallback_rate']:.2%} exceeds threshold {max_rate:.2%}",
                )

        if "drift_alerts_per_hour" in metrics:
            max_alerts = thresholds.get("max_drift_alerts_per_hour", 10)
            if metrics["drift_alerts_per_hour"] > max_alerts:
                return (
                    True,
                    f"drift_alerts_per_hour {metrics['drift_alerts_per_hour']} exceeds threshold {max_alerts}",
                )

        if "avg_latency_ms" in metrics:
            max_latency = thresholds.get("max_avg_latency_ms", 500.0)
            if metrics["avg_latency_ms"] > max_latency:
                return (
                    True,
                    f"avg_latency_ms {metrics['avg_latency_ms']} exceeds threshold {max_latency}",
                )

        return False, "within_thresholds"

    def get_traffic_percentages(self) -> list[int]:
        """Get available traffic percentage options."""
        return self.DEFAULT_TRAFFIC_PERCENTAGES.copy()


# Global manager instance
canary_manager = CanaryManager()
