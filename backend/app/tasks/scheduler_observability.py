"""调度器任务域：金丝雀自动回滚检查 + 漂移监测。（W2-1c 2026-12-02，自 app/tasks/scheduler.py 按任务域拆出）"""

from __future__ import annotations

import logging

from app.core.database import AsyncSessionLocal

logger = logging.getLogger(__name__)


async def _canary_auto_rollback_check_impl():
    async with AsyncSessionLocal() as db:
        from app.services.auto_rollback_service import auto_rollback_service

        results = await auto_rollback_service.check_all_canaries(db, source="celery")
        # H-AUDIT-01 修复: execute_rollback 仅 flush (C-Svc-1), 此处必须 commit,
        # 否则回滚状态/rollback_reason/ended_at 随 session 关闭全部丢失,
        # 自动回滚静默失效. (对照 drift 路径 scheduler.py drift_monitoring_check_impl)
        await db.commit()
        for result in results:
            if result.should_rollback:
                logger.warning(
                    "Auto-rollback triggered for canary %d: %s",
                    result.canary_id,
                    result.reason,
                )
            else:
                logger.debug(
                    "Canary %d health check: %s (metrics: %s)",
                    result.canary_id,
                    result.reason,
                    result.metrics,
                )


async def _drift_monitoring_check_impl():
    from app.services.drift_monitoring_service import drift_monitoring_service

    async with AsyncSessionLocal() as db:
        results = await drift_monitoring_service.check_all_modalities(db)
        for r in results:
            if r.psi > 0.25:
                logger.warning(
                    "Drift detected: modality=%s feature=%s PSI=%.4f KL=%.4f alert=%s",
                    r.modality, r.feature, r.psi, r.kl, r.alert_created,
                )
            else:
                logger.debug(
                    "Drift check: modality=%s PSI=%.4f (baseline=%d current=%d)",
                    r.modality, r.psi, r.baseline_n, r.current_n,
                )
        # S4 P4 修复: 提交事务, 确保 DriftAlert 记录持久化 (此前仅 flush 未 commit, 导致告警丢失)
        await db.commit()
