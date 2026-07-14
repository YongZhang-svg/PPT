"""预约调度器

后台定时任务，每 interval 秒检查当前是否在执行窗口内。
执行窗口通过 reservation_date_config 表按星期几配置，
并可被逐日覆盖。

窗口内时，从 tasks 表中取出 status='scheduled' 的预约，
转入 pending 状态并提交 Worker 执行。
"""

import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)


def _seconds_until_next_check(interval: int) -> float:
    return float(interval)


class ReservationScheduler:
    """预约调度器"""

    def __init__(self, task_store=None, ws_manager=None):
        self.task_store = task_store
        self.ws_manager = ws_manager
        self._task: Optional[asyncio.Task] = None

    def _get_current_window(self, now: datetime = None) -> Optional[dict]:
        """判断当前是否在执行窗口内

        通过 reservation_date_config 获取每天的 start_hour / start_day_offset
        和 end_hour / end_day_offset，用显式 offset 控制跨天。

        Returns:
            {"slot_date": date, "max_slots": int} 或在窗口外返回 None
        """
        if now is None:
            now = datetime.now()

        from .reservation_store import get_schedule_for_date

        for delta in (0, 1):
            check_date = now.date() - timedelta(days=delta)
            schedule = get_schedule_for_date(check_date)
            if not schedule:
                continue

            sh = schedule.get("start_hour", 21)
            sdo = schedule.get("start_day_offset", 0)
            eh = schedule.get("end_hour", 7)
            edo = schedule.get("end_day_offset", 1)

            window_start = datetime.combine(check_date, datetime.min.time()) + timedelta(days=sdo, hours=sh)
            window_end = datetime.combine(check_date, datetime.min.time()) + timedelta(days=edo, hours=eh)

            if window_start <= now < window_end:
                return {
                    "slot_date": check_date,
                    "max_slots": schedule.get("slot_limit", 150),
                }

        return None

    async def start(self, interval: int = 300):
        """启动调度器，每 interval 秒检查一次"""
        logger.info(f"ReservationScheduler started (interval={interval}s)")
        self._task = asyncio.create_task(self._run_loop(interval))

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run_loop(self, interval: int):
        while True:
            try:
                await self._check_and_execute()
            except Exception as e:
                logger.error(f"Reservation scheduler error: {e}")
            await asyncio.sleep(interval)

    async def _check_and_execute(self):
        """核心逻辑：检查执行窗口并提交预约任务"""
        now = datetime.now()
        window = self._get_current_window(now)
        if not window:
            return

        slot_date = window["slot_date"]
        max_slots = window["max_slots"]

        # 1. 检查当前运行中的预约任务数
        reserved_running = self._count_reserved_running()
        available = settings.RESERVATION_MAX_CONCURRENT - reserved_running

        if available <= 0:
            logger.debug(
                f"Reservation concurrency full ({reserved_running}/"
                f"{settings.RESERVATION_MAX_CONCURRENT})"
            )
            return

        # 2. 获取待执行的预约任务（按创建时间排序）
        scheduled_tasks = self.task_store.get_scheduled_tasks(
            slot_date=slot_date, limit=available
        )

        if not scheduled_tasks:
            return

        logger.info(
            f"Reservation window active for {slot_date}, "
            f"found {len(scheduled_tasks)} scheduled tasks "
            f"(running={reserved_running}, available={available})"
        )

        # 3. 逐个提交
        for task in scheduled_tasks:
            try:
                await self._submit_reservation_task(task)
            except Exception as e:
                logger.error(
                    f"Failed to submit scheduled task {task.get('task_id')}: {e}"
                )

    def _count_reserved_running(self) -> int:
        """统计运行中的预约任务数"""
        try:
            return self.task_store.count_reserved_running()
        except Exception as e:
            logger.warning(f"Failed to count reserved running: {e}")
            return 0

    async def _submit_reservation_task(self, task: dict):
        """将 scheduled 任务转为 pending，提交 Worker 执行"""
        task_id = task["task_id"]
        model = task.get("model", "GLM-5.1")

        # 更新任务状态为 pending（附带 execution_start）
        self.task_store.update_task(
            task_id,
            status="pending",
            execution_start=time.time(),
            message="预约任务开始执行",
        )

        logger.info(f"Scheduled task {task_id} moved to pending for execution")

        # 提交到 Worker
        if hasattr(self, "_submit_to_worker"):
            await self._submit_to_worker(task_id, model)

    async def _submit_to_worker(self, task_id: str, model: str):
        """提交任务到 Worker"""
        from ..main import worker
        if worker:
            submitted, position = await worker.submit_task(
                task_id, model=model, is_reserved=True
            )
            if submitted:
                logger.info(f"Scheduled task {task_id} submitted to worker")
            else:
                logger.info(
                    f"Scheduled task {task_id} queued at position {position}"
                )
        else:
            logger.warning(f"No worker available for scheduled task {task_id}")
