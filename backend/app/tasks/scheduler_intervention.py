"""调度器任务域：每日干预检查。（W2-1c 2026-12-02，自 app/tasks/scheduler.py 按任务域拆出）"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal
from app.models.intervention import InterventionPlan, InterventionTask, TaskExecution

logger = logging.getLogger(__name__)


async def _daily_intervention_check_impl():
    async with AsyncSessionLocal() as db:
        active_plans_stmt = select(InterventionPlan).where(
            InterventionPlan.status == "active"
        )
        plans = (await db.execute(active_plans_stmt)).scalars().all()

        # P1-E 修复：日志添加业务上下文（计划数、完成任务数）
        plan_count = len(plans)
        completed_plan_count = 0
        execution_created_count = 0

        # L-ML-9 确认：end_date 为 Date 列（naive），today 取 naive UTC 日期，与 H-ML-5 保持一致
        today = datetime.now(UTC).date()

        # AUDIT-2026-10-05-P0修复：按 plan 粒度提交 + 消除 N+1。
        #
        # 原实现在循环全部结束后才 commit（单次事务），而本任务
        # soft_time_limit=160s：一旦中途超时，SoftTimeLimitExceeded 会让整个
        # 事务回滚，**当日已创建的全部 TaskExecution 丢失**。
        # 心理健康场景下"干预任务未生成"等同漏报，故按 plan 边界提交 ——
        # 已完成的 plan 独立落盘，超时只影响未处理完的部分。
        #
        # 幂等前提：TaskExecution 上有唯一约束
        # uq_task_execution_task_user_date(task_id, user_id, scheduled_date)，
        # 重跑不会产生重复行，因此按批次提交是安全的。
        for plan in plans:
            if plan.end_date and plan.end_date < today:
                plan.status = "completed"
                completed_plan_count += 1
                await db.commit()
                continue

            tasks_stmt = select(InterventionTask).where(
                InterventionTask.plan_id == plan.id
            )
            tasks = (await db.execute(tasks_stmt)).scalars().all()

            # 只处理 daily 任务（原实现对全部 tasks 查 TaskExecution，
            # 但仅 daily 分支会创建记录，非daily 的查询纯属浪费）
            daily_tasks = [
                t for t in tasks if (t.schedule or "daily").strip().lower() == "daily"
            ]

            if daily_tasks:
                task_ids = [t.id for t in daily_tasks]

                # 一次性查出这些 task 在 today 已有执行记录的行，
                # 取代原实现「每 task 一次 SELECT」与末尾「两次 count」共 N+3 次查询
                existing_stmt = select(TaskExecution.task_id).where(
                    TaskExecution.user_id == plan.user_id,
                    TaskExecution.task_id.in_(task_ids),
                    TaskExecution.scheduled_date == today,
                )
                existing_ids = set((await db.execute(existing_stmt)).scalars().all())

                for task in daily_tasks:
                    if task.id in existing_ids:
                        continue
                    db.add(
                        TaskExecution(
                            task_id=task.id,
                            user_id=plan.user_id,
                            scheduled_date=today,
                            status="pending",
                        )
                    )
                    execution_created_count += 1

                # 进度统计：单条聚合替代两条 count
                progress_stmt = select(
                    func.count(TaskExecution.id),
                    func.count(TaskExecution.id).filter(
                        TaskExecution.status == "completed"
                    ),
                ).where(
                    TaskExecution.user_id == plan.user_id,
                    TaskExecution.task_id.in_(task_ids),
                )
                total, completed = (await db.execute(progress_stmt)).one()
                if total > 0:
                    plan.progress = int(completed / total * 100)

            # 按 plan 边界提交：保证超时只丢当前未完成的 plan
            await db.commit()

        await db.commit()
        logger.info(
            "Daily intervention check summary: plans=%d, completed_plans=%d, executions_created=%d",
            plan_count,
            completed_plan_count,
            execution_created_count,
        )
