"""调度器任务域：日志/IP/风险评估/监测日志四类归档与脱敏。（W2-1c 2026-12-02，自 app/tasks/scheduler.py 按任务域拆出）"""

from __future__ import annotations

import logging

from app.core.database import AsyncSessionLocal

logger = logging.getLogger(__name__)


async def _weekly_log_archive_impl():
    async with AsyncSessionLocal() as db:
        from app.services.admin_service import AdminService

        service = AdminService(db)
        count = await service.archive_old_logs(days=90)
        logger.info("Archived %d old operation logs", count)


async def _mask_old_ips_impl():
    async with AsyncSessionLocal() as db:
        from app.services.admin_service import AdminService

        service = AdminService(db)
        count = await service.mask_old_ips(days=30)
        logger.info("Masked IPs for %d old operation logs", count)


async def _weekly_risk_assessment_archive_impl():
    async with AsyncSessionLocal() as db:
        from app.services.admin_service import AdminService

        service = AdminService(db)
        count = await service.archive_old_risk_assessments(days=365)
        logger.info("Archived %d old risk assessments", count)


async def _weekly_monitoring_logs_archive_impl():
    async with AsyncSessionLocal() as db:
        from app.services.admin_service import AdminService

        service = AdminService(db)
        count = await service.archive_old_monitoring_logs(days=180)
        logger.info("Archived %d old monitoring logs", count)
