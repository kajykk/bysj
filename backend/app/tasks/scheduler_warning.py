"""调度器任务域：过期预警提醒（审计留痕 record_audit）。（W2-1c 2026-12-02，自 app/tasks/scheduler.py 按任务域拆出）"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.audit import record_audit
from app.core.database import AsyncSessionLocal
from app.models.risk import WarningNotification

logger = logging.getLogger(__name__)


async def _stale_warning_reminder_impl() -> dict[str, int]:
    """扫描 24h 未处理的高等级预警，留下**可复核的痕迹**并上报。

    P0-FIX-2026-10-11：原实现只 ``logger.info`` 打一行就算结束 —— 整个任务是
    纯空跑。这个问题在心理健康场景里不是"功能没做完"，而是**失效的兜底**：
    风险扫描负责产生预警，这个任务本该在预警被漏掉时兜底提醒，结果它自己也
    只在日志里嘟囔，运维看不到、咨询师收不到、事后无法复盘。

    现在做两件真实的事：
    1. 逐条写 ``OperationLog``（action_type=``warning.stale_reminder``）—— 持久、
       可查询、可被第二人复核，且天然带 counselor_id 指向责任咨询师；
    2. 有滞留时发一条 **error 级** Sentry 事件（无滞留则完全静默，避免噪声）。

    刻意**不**做的事：不改 ``WarningNotification`` 的状态字段、不重复给咨询师
    发 WebSocket 推送。前者会与咨询师的实际处理动作抢写同一条记录、把
    ``is_handled`` 语义搞乱；后者在没有降级通道的前提下重推只会刷屏并掩盖
    "为什么没送达"这个真问题。重复推送的缺口另见 P1（需引入独立的提醒记录表）。
    """
    reminded = 0
    async with AsyncSessionLocal() as db:
        # H-ML-5 修复：DB 列为 naive datetime，使用 naive UTC 比较
        cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=24)
        unhandled_stmt = select(WarningNotification).where(
            WarningNotification.is_handled.is_(False),
            WarningNotification.created_at < cutoff,
            WarningNotification.current_level >= 3,
        )
        stale_warnings = (await db.execute(unhandled_stmt)).scalars().all()

        for warning in stale_warnings:
            if not warning.counselor_id:
                # 没有归属咨询师的预警无法提醒到人，但仍需留痕，
                # 否则「分配环节漏掉」这个根因在数据上完全看不见。
                logger.warning(
                    "stale_warning_reminder: Warning %d (user=%d, level=%d) "
                    "滞留超 24h 且未分配咨询师",
                    warning.id,
                    warning.user_id,
                    warning.current_level,
                )
            else:
                logger.info(
                    "Reminder: Warning %d for user %d is unhandled for >24h (counselor: %d)",
                    warning.id,
                    warning.user_id,
                    warning.counselor_id,
                )
            # P2-33 第六批：改走统一审计 helper（detail 统一为 JSON 对象）。
            # 原 json.dumps(..., default=str) 的容错语义由 helper 内的
            # default=str 承接（见 app/core/audit.py）：异常值退化成字符串，
            # 不让单条字段类型异常拖垮整批提醒。datetime 仍显式 isoformat，
            # 保持可读格式（不依赖 str(datetime) 的 "2026-10-15 04:25:00" 形态）。
            # 滞留提醒由 Celery beat 触发，无 HTTP 上下文 → request=None；
            # 平台级系统操作 → tenant_id=None。
            await record_audit(
                db,
                actor_id=None,
                actor_role="system",
                action="warning.stale_reminder",
                target_type="warning_notification",
                target_id=warning.id,
                detail={
                    "user_id": warning.user_id,
                    "counselor_id": warning.counselor_id,
                    "current_level": warning.current_level,
                    "created_at": (
                        warning.created_at.isoformat()
                        if warning.created_at
                        else None
                    ),
                    "cutoff": cutoff.isoformat(),
                },
                request=None,
                tenant_id=None,
            )
            reminded += 1

        if reminded:
            await db.commit()

    if reminded:
        logger.warning(
            "stale_warning_reminder: %d 条高等级预警滞留超 24h 未处理，已留痕待跟进",
            reminded,
        )
        try:
            from app.core.sentry import capture_message

            capture_message(
                f"{reminded} 条高等级预警滞留超 24h 未处理（current_level>=3）",
                level="error",
            )
        except Exception:  # noqa: BLE001
            logger.debug("Sentry capture_message 调用失败", exc_info=True)

    return {"reminded": reminded}
