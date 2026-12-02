"""Celery 调度任务门面（W2-1c 拆分后仅保留 12 个 @celery_app.task 包装器与兼容 re-export）。

任务实现按域拆至 app/tasks/scheduler_{support,risk,warning,intervention,archive,observability,cleanup}.py；
拆分约定与守门见 docs/GATES_CONVENTION.md。任务名保持 app.tasks.scheduler.<task> 自动命名不变
（celery_app.py 路由表与 beat 调度依赖此前缀），私有符号经 re-export 兼容 tests/gates 与 tests/tasks 引用。
"""

from __future__ import annotations

import logging

from app.core.celery_app import celery_app
from app.core.celery_async import get_celery_loop
from app.core.celery_async import run_async as _run_async
from app.tasks.scheduler_archive import (
    _mask_old_ips_impl,
    _weekly_log_archive_impl,
    _weekly_monitoring_logs_archive_impl,
    _weekly_risk_assessment_archive_impl,
)
from app.tasks.scheduler_cleanup import (
    _cleanup_experiment_artifacts_impl,
    _cleanup_uploads_dir_impl,
    _collect_upload_ref,
    _load_referenced_upload_paths,
)
from app.tasks.scheduler_intervention import _daily_intervention_check_impl
from app.tasks.scheduler_observability import (
    _canary_auto_rollback_check_impl,
    _drift_monitoring_check_impl,
)
from app.tasks.scheduler_risk import (
    _RISK_SCAN_PAGE_SIZE,
    _daily_risk_scan_impl,
)
from app.tasks.scheduler_support import (
    _NOTIFY_MAX_ATTEMPTS,
    _notify_warning,
    _to_aware_utc,
)
from app.tasks.scheduler_warning import _stale_warning_reminder_impl

__all__ = [
    "_NOTIFY_MAX_ATTEMPTS",
    "_RISK_SCAN_PAGE_SIZE",
    "_canary_auto_rollback_check_impl",
    "_cleanup_experiment_artifacts_impl",
    "_cleanup_uploads_dir_impl",
    "_collect_upload_ref",
    "_daily_intervention_check_impl",
    "_daily_risk_scan_impl",
    "_drift_monitoring_check_impl",
    "_load_referenced_upload_paths",
    "_mask_old_ips_impl",
    "_notify_warning",
    "_stale_warning_reminder_impl",
    "_to_aware_utc",
    "_weekly_log_archive_impl",
    "_weekly_monitoring_logs_archive_impl",
    "_weekly_risk_assessment_archive_impl",
    "canary_auto_rollback_check",
    "cleanup_experiment_artifacts_task",
    "cleanup_training_jobs_task",
    "cleanup_uploads_dir_task",
    "daily_intervention_check",
    "daily_risk_scan",
    "drift_monitoring_check",
    "mask_old_ips_task",
    "stale_warning_reminder",
    "weekly_log_archive",
    "weekly_monitoring_logs_archive",
    "weekly_risk_assessment_archive",
]

logger = logging.getLogger(__name__)
_get_loop = get_celery_loop


@celery_app.task(
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    time_limit=300,
    soft_time_limit=270,
)
def daily_risk_scan(self):
    logger.info("Starting daily risk scan")
    # P1-P3 修复：原代码声明 max_retries=2 但无 try/except + self.retry()，
    # 导致任务失败后不会重试，max_retries 配置形同虚设。
    # 改为：捕获异常后调用 self.retry() 触发重试（受 max_retries 限制）。
    try:
        _run_async(_daily_risk_scan_impl())
    except Exception as exc:
        logger.warning("Daily risk scan failed, will retry: %s", exc, exc_info=True)
        raise self.retry(exc=exc)
    logger.info("Daily risk scan completed")


@celery_app.task(bind=True, max_retries=1, time_limit=120, soft_time_limit=100)
def stale_warning_reminder(self):
    logger.info("Starting stale warning reminder")
    try:
        _run_async(_stale_warning_reminder_impl())
    except Exception as exc:
        logger.warning(
            "Stale warning reminder failed, will retry: %s", exc, exc_info=True
        )
        raise self.retry(exc=exc)
    logger.info("Stale warning reminder completed")


@celery_app.task(bind=True, max_retries=1, time_limit=180, soft_time_limit=160)
def daily_intervention_check(self):
    logger.info("Starting daily intervention check")
    try:
        _run_async(_daily_intervention_check_impl())
    except Exception as exc:
        logger.warning(
            "Daily intervention check failed, will retry: %s", exc, exc_info=True
        )
        raise self.retry(exc=exc)
    logger.info("Daily intervention check completed")


@celery_app.task(bind=True, max_retries=1, time_limit=120, soft_time_limit=100)
def weekly_log_archive(self):
    logger.info("Starting weekly log archive")
    try:
        _run_async(_weekly_log_archive_impl())
    except Exception as exc:
        logger.warning("Weekly log archive failed, will retry: %s", exc, exc_info=True)
        raise self.retry(exc=exc)
    logger.info("Weekly log archive completed")


@celery_app.task(
    bind=True, max_retries=2, default_retry_delay=30, time_limit=60, soft_time_limit=50
)
def mask_old_ips_task(self):
    """SEC-P2-008: 掩码 30 天前的 OperationLog.ip_address (GDPR 合规).

    与 weekly_log_archive 配合:
    - 30 天后: 掩码 IP (保留网络段, 仍可用于异常检测)
    - 90 天后: 删除整条记录 (archive_old_logs)
    """
    logger.info("Starting mask old IPs task (SEC-P2-008)")
    try:
        _run_async(_mask_old_ips_impl())
    except Exception as exc:
        logger.warning(
            "Mask old IPs task failed, will retry: %s", exc, exc_info=True
        )
        raise self.retry(exc=exc)
    logger.info("Mask old IPs task completed")


@celery_app.task(
    bind=True, max_retries=2, default_retry_delay=30, time_limit=120, soft_time_limit=100
)
def weekly_risk_assessment_archive(self):
    """PERF-P2-003: 归档 (删除) 365 天前的 RiskAssessment 记录.

    长期累积的 risk_assessments 表会拖慢查询, 每周清理一次超过 365 天的记录.
    维护 is_latest 标志位 (PERF-P2-002): 被删除的 is_latest=True 记录
    会从剩余记录中重新标记一条最新的.
    WarningNotification.risk_assessment_id 外键 ondelete="SET NULL" 自动处理.
    """
    logger.info("Starting weekly risk assessment archive (PERF-P2-003)")
    try:
        _run_async(_weekly_risk_assessment_archive_impl())
    except Exception as exc:
        logger.warning(
            "Weekly risk assessment archive failed, will retry: %s",
            exc,
            exc_info=True,
        )
        raise self.retry(exc=exc)
    logger.info("Weekly risk assessment archive completed")


@celery_app.task(
    bind=True, max_retries=2, default_retry_delay=30, time_limit=120, soft_time_limit=100
)
def weekly_monitoring_logs_archive(self):
    """RES-P2-005: 归档 (删除) 180 天前的 MonitoringLog 记录.

    监控日志 (inference/fallback/drift_alert/canary_switch 等) 增长迅速,
    每周清理一次超过 180 天的记录, 避免监控日志表拖慢查询.
    与 archive_old_logs (OperationLog, 90 天) 分离, 监控日志保留更久用于趋势分析.
    """
    logger.info("Starting weekly monitoring logs archive (RES-P2-005)")
    try:
        _run_async(_weekly_monitoring_logs_archive_impl())
    except Exception as exc:
        logger.warning(
            "Weekly monitoring logs archive failed, will retry: %s",
            exc,
            exc_info=True,
        )
        raise self.retry(exc=exc)
    logger.info("Weekly monitoring logs archive completed")


@celery_app.task(
    bind=True, max_retries=2, default_retry_delay=30, time_limit=60, soft_time_limit=50
)
def canary_auto_rollback_check(self):
    logger.info("Starting canary auto-rollback check")
    try:
        _run_async(_canary_auto_rollback_check_impl())
    except Exception as exc:
        logger.warning(
            "Canary auto-rollback check failed, will retry: %s", exc, exc_info=True
        )
        raise self.retry(exc=exc)
    logger.info("Canary auto-rollback check completed")


@celery_app.task(
    bind=True, max_retries=1, default_retry_delay=60, time_limit=120, soft_time_limit=100
)
def drift_monitoring_check(self):
    """S4 P3: 漂移监测 — 计算 PSI/KL 并写入 DriftAlert + Gauge.

    每小时从 RiskAssessment 读取各模态评分, 计算 baseline(7d) vs current(24h) 的
    PSI/KL, 写入 model_drift_psi/model_drift_kl Gauge (Grafana) 和 DriftAlert 表 (auto-rollback).
    """
    logger.info("Starting drift monitoring check")
    try:
        _run_async(_drift_monitoring_check_impl())
    except Exception as exc:
        logger.warning("Drift monitoring check failed, will retry: %s", exc, exc_info=True)
        raise self.retry(exc=exc)
    logger.info("Drift monitoring check completed")


@celery_app.task(
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    time_limit=120,
    soft_time_limit=100,
)
def cleanup_training_jobs_task(self):
    """RES-P1-005: 清理 TRAINING_JOBS 字典中的旧任务 (每 6 小时).

    调用 model_predict_service.cleanup_old_training_jobs() 清理超出上限
    (TRAINING_JOBS_MAX_SIZE=100) 的已完成任务.
    """
    logger.info("Starting TRAINING_JOBS cleanup")
    try:
        from app.services.model_predict_service import cleanup_old_training_jobs

        removed = cleanup_old_training_jobs()
        logger.info("TRAINING_JOBS cleanup completed: removed=%d", removed)
    except Exception as exc:
        logger.warning("TRAINING_JOBS cleanup failed: %s", exc, exc_info=True)
        raise self.retry(exc=exc)


@celery_app.task(
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    time_limit=300,
    soft_time_limit=280,
)
def cleanup_uploads_dir_task(self):
    """RES-P1-006: 清理 uploads/ 目录中的过期文件 (每日 03:30).

    删除 uploads/{user_id}/ 下超过 30 天未访问的文件 (基于 mtime).
    公共目录 (audio/content) 不清理.
    SEC-AUDIT-07: 清理前先查询 DB 引用 (头像/证书/上传审计日志), 仍被引用的文件不清理.
    """
    logger.info("Starting uploads/ directory cleanup")
    try:
        # SEC-AUDIT-07: 加载 DB 引用集合 (失败时 _load_referenced_upload_paths 降级为空集)
        referenced = _run_async(_load_referenced_upload_paths())
        removed = _cleanup_uploads_dir_impl(referenced=referenced)
        logger.info(
            "uploads/ cleanup completed: removed=%d files (db-referenced=%d)",
            removed,
            len(referenced),
        )
    except Exception as exc:
        logger.warning("uploads/ cleanup failed: %s", exc, exc_info=True)
        raise self.retry(exc=exc)


@celery_app.task(
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    time_limit=300,
    soft_time_limit=280,
)
def cleanup_experiment_artifacts_task(self):
    """RES-P1-007: 清理 experiment_trainer artifact (每周一 04:00).

    删除 models/trained/ 下超出保留数量的旧训练产物目录.
    保留最近 10 个 model_name 目录, 按 saved_at 排序.
    """
    logger.info("Starting experiment artifacts cleanup")
    try:
        removed = _cleanup_experiment_artifacts_impl()
        logger.info("experiment artifacts cleanup completed: removed=%d dirs", removed)
    except Exception as exc:
        logger.warning("experiment artifacts cleanup failed: %s", exc, exc_info=True)
        raise self.retry(exc=exc)
