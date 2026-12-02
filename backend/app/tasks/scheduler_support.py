"""调度器共享支撑：_notify_warning 双通道推送（AUDIT-2026-09-28-P0-2）与 _to_aware_utc。（W2-1c 2026-12-02，自 app/tasks/scheduler.py 按任务域拆出）

拆分约定与守门见 docs/GATES_CONVENTION.md；facade 为 app/tasks/scheduler.py。"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


# AUDIT-2026-09-28-P0-2: 预警推送的最大尝试次数（首次 + 就地重试）。
# WebSocket 推送失败多由连接重建/网络抖动引起，就地重试一次即可自愈绝大多数情况；
# 仍失败才计入 warning_notify_failed_total 并升级为 error 日志。
_NOTIFY_MAX_ATTEMPTS = 2


def _to_aware_utc(dt: datetime) -> datetime:
    """将 naive datetime 视为 UTC 并转为 aware，避免 aware/naive 相减抛 TypeError。

    模型列使用 DateTime（无 timezone），DB 返回 naive datetime；
    而代码中统一使用 datetime.now(UTC)（aware）做比较，需先归一化。
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


async def _notify_warning(
    user_id: int,
    warning_id: int,
    risk_level: int,
    trigger_reason: str,
    counselor_id: int | None,
    db: AsyncSession | None = None,
) -> bool:
    """推送预警通知，返回是否至少有一个通道送达。

    AUDIT-2026-09-28-P0-2 修复：原实现在 except 中仅 ``logger.warning`` 后返回 None，
    调用方无从得知失败——DB 里 WarningNotification 状态正常，实际咨询师从未收到，
    形成"预警已生成但无人知晓"的静默漏报，且事后无法发现（心理健康场景后果严重）。

    修复后：
    - 失败先就地重试（网络抖动/连接重建常可自愈）；
    - 传入 ``db`` 时额外向绑定咨询师的邮箱发送预警邮件（``counselor_id`` 为空则跳过）；
    - 仅当 WebSocket 与邮件**都未送达**时返回 False，并以 **error** 级别记录完整上下文
      （warning_id/user_id/counselor_id/risk_level），便于日志告警规则命中；
    - 递增 ``warning_notify_failed_total`` 指标，供 Prometheus 告警。

    Returns:
        True 表示至少一个通道送达；False 表示全部失败（调用方应记录/兜底）。
    """
    ws_ok = False
    last_exc: BaseException | None = None
    for attempt in range(1, _NOTIFY_MAX_ATTEMPTS + 1):
        try:
            from app.core.contracts import normalize_risk_level
            from app.core.ws import notify_counselor, notify_warning

            level_str = normalize_risk_level(risk_level)
            await notify_warning(user_id, warning_id, level_str, trigger_reason)
            if counselor_id:
                await notify_counselor(counselor_id, user_id, warning_id, level_str)
            ws_ok = True
            break
        except Exception as exc:  # noqa: BLE001 - 通知失败不应中断批量扫描
            last_exc = exc
            logger.warning(
                "WebSocket notification attempt %d/%d failed for warning %d: %s",
                attempt,
                _NOTIFY_MAX_ATTEMPTS,
                warning_id,
                exc,
                exc_info=True,
            )

    email_ok = False
    if counselor_id and db is not None:
        try:
            from app.services.warning_email import send_warning_email

            email_ok = await send_warning_email(
                warning_id=warning_id,
                user_id=user_id,
                counselor_id=counselor_id,
                risk_level=risk_level,
                trigger_reason=trigger_reason,
                db=db,
            )
        except Exception as exc:  # noqa: BLE001 - 邮件通道失败不得中断扫描
            logger.warning(
                "预警邮件发送异常 warning_id=%s counselor_id=%s: %s",
                warning_id,
                counselor_id,
                exc,
                exc_info=True,
            )

    if ws_ok or email_ok:
        return True

    # 全部通道失败：升级为 error，确保不会淹没在 warning 里
    logger.error(
        "AUDIT-P0-2 预警推送最终失败: warning_id=%s user_id=%s counselor_id=%s "
        "risk_level=%s trigger_reason=%r —— 该预警已入库但咨询师既未收到实时通知，"
        "也未收到预警邮件，需人工或兜底任务补发. 最后错误: %s",
        warning_id,
        user_id,
        counselor_id,
        risk_level,
        trigger_reason,
        last_exc,
    )
    try:
        from app.core.metrics import warning_notify_failed_total

        warning_notify_failed_total.inc()
    except Exception:  # noqa: BLE001 - 指标不可用不应影响主流程
        logger.debug("warning_notify_failed_total 指标上报失败", exc_info=True)

    # AUDIT-2026-10-05: 接入 Sentry。
    # 该路径此前只有日志 + 指标, Sentry 侧**零业务调用点** —— 监控资产空转,
    # 以为接了异常聚合, 实际排查仍只能 grep 日志。此处是全系统后果最重的
    # 失败点(预警已入库但咨询师未收到, 心理健康场景等同漏报), 最该上报。
    # 附加业务上下文, 便于在 Sentry 直接定位到具体 warning/user/counselor。
    try:
        from app.core.sentry import capture_exception

        capture_exception(
            last_exc if last_exc else RuntimeError("预警推送重试耗尽"),
            warning_id=warning_id,
            user_id=user_id,
            counselor_id=counselor_id,
            risk_level=risk_level,
            trigger_reason=trigger_reason,
            attempts=_NOTIFY_MAX_ATTEMPTS,
            module="scheduler.notify_warning_with_retry",
        )
    except Exception:  # noqa: BLE001 - 上报失败绝不能影响主流程
        logger.debug("Sentry capture_exception 调用失败", exc_info=True)

    return False
