"""预约调度器

后台定时任务，每 interval 秒检查当前是否在执行窗口内。
执行窗口通过 reservation_schedule 表按星期几配置，
并可被 reservation_date_overrides 表逐日覆盖。

例如默认窗口：
  - Mon-Thu：当日 21:00 → 次日 07:00
  - Fri：    当日 21:00 → 次日 07:00
  - Sat：    当日 07:00 → 次日 07:00
  - Sun：    当日 07:00 → 次日 07:00

在窗口内时，从 reservations 表中取出 pending 的预约，
创建实际 task（is_reserved=true）并提交执行。
"""

import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import Optional

from ..core.config import settings

logger = logging.getLogger(__name__)


def _seconds_until_next_check(interval: int) -> float:
    """返回下一次检查前的秒数，避免忙等"""
    return float(interval)


class ReservationScheduler:
    """预约调度器"""

    def __init__(self, task_store=None, ws_manager=None):
        self.task_store = task_store
        self.ws_manager = ws_manager
        self._task: Optional[asyncio.Task] = None
        self._reservation_store = None  # 延迟导入

    @property
    def reservation_store(self):
        if self._reservation_store is None:
            from .reservation_store import (
                get_pending_reservations, mark_reservation_processing,
                update_reservation_status, get_used_slots,
                get_schedule_for_date,
            )
            self._reservation_store = {
                "get_pending": get_pending_reservations,
                "mark_processing": mark_reservation_processing,
                "update_status": update_reservation_status,
                "get_used_slots": get_used_slots,
                "get_schedule": get_schedule_for_date,
            }
        return self._reservation_store

    def _get_current_window(self, now: datetime = None) -> Optional[dict]:
        """判断当前是否在执行窗口内

        通过 reservation_schedule 表获取每天的窗口定义（start/end 小时 + 日期偏移），
        精确计算 datetime 级的窗口范围。

        只需要检查「今天」和「昨天」窗口是否包含 now，
        因为所有窗口均不超过 24 小时跨度。

        Returns:
            {"slot_date": date, "max_slots": int} 或在窗口外返回 None
        """
        if now is None:
            now = datetime.now()

        get_schedule = self.reservation_store["get_schedule"]

        # 今天 和 昨天 的窗口可能包含当前时间
        for delta in (0, 1):
            check_date = now.date() - timedelta(days=delta)
            schedule = get_schedule(check_date)

            window_start = datetime.combine(check_date, datetime.min.time()) + timedelta(
                days=schedule["start_day_offset"],
                hours=schedule["start_hour"]
            )
            window_end = datetime.combine(check_date, datetime.min.time()) + timedelta(
                days=schedule["end_day_offset"],
                hours=schedule["end_hour"]
            )

            if window_start <= now < window_end:
                return {
                    "slot_date": check_date,
                    "max_slots": schedule["slot_limit"],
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

        # 2. 获取待执行的预约（按创建时间排序）
        pending_reservations = self.reservation_store["get_pending"](
            slot_date=slot_date, limit=available
        )

        if not pending_reservations:
            return

        logger.info(
            f"Reservation window active for {slot_date}, "
            f"found {len(pending_reservations)} pending reservations "
            f"(running={reserved_running}, available={available})"
        )

        # 3. 逐个提交预约任务
        for reservation in pending_reservations:
            try:
                await self._submit_reservation_task(reservation)
            except Exception as e:
                logger.error(
                    f"Failed to submit reservation {reservation.get('id')}: {e}"
                )

    def _count_reserved_running(self) -> int:
        """统计运行中的预约任务数"""
        try:
            return self.task_store.count_reserved_running()
        except Exception as e:
            logger.warning(f"Failed to count reserved running: {e}")
            return 0

    async def _submit_reservation_task(self, reservation: dict):
        """将预约记录转换为实际 task 并提交执行"""
        import uuid
        from ..models.task_models import TaskStatus

        reservation_id = reservation["id"]
        login_name = reservation.get("login_name", "")
        user_name = reservation.get("user_name", "")
        linked_org_name = reservation.get("linked_org_name", "")
        prompt = reservation.get("prompt", "")
        enhanced_prompt = reservation.get("enhanced_prompt")
        page_count = reservation.get("page_count", "auto")
        template = reservation.get("template", "ai")
        # 预约任务固定使用 GLM-5.1 节点
        model = "GLM-5.1"

        # 标记预约为 processing
        self.reservation_store["mark_processing"](reservation_id)

        # 创建 task（is_reserved=true）
        task_id = uuid.uuid4().hex[:12]

        now = time.time()
        from ..core.config import settings as s
        with self._get_task_cursor() as cur:
            cur.execute(
                """INSERT INTO tasks
                   (task_id, prompt, enhanced_prompt, page_count, template, model,
                    status, created_at, message, node_id, login_name, user_name,
                    linked_org_name, is_reserved, reservation_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   RETURNING *""",
                (task_id, prompt, enhanced_prompt or prompt, page_count, template,
                 model, TaskStatus.PENDING, now, "预约任务已提交",
                 s.MACHINE_ID, login_name, user_name, linked_org_name,
                 True, reservation_id)
            )

        logger.info(
            f"Created reserved task {task_id} from reservation {reservation_id}"
        )

        # 更新 reservation 的 task_ids
        existing_ids = reservation.get("task_ids") or []
        existing_ids.append(task_id)
        self.reservation_store["update_status"](
            reservation_id, "processing",
            task_ids=existing_ids
        )

        # 提交到 Worker 执行
        if hasattr(self, '_submit_to_worker'):
            await self._submit_to_worker(task_id, model)

    def _get_task_cursor(self):
        from .task_store import task_store
        return task_store._get_cursor()

    async def _submit_to_worker(self, task_id: str, model: str):
        """提交任务到 Worker"""
        from ..main import worker
        if worker:
            submitted, position = await worker.submit_task(task_id, model=model,
                                                           is_reserved=True)
            if submitted:
                logger.info(f"Reserved task {task_id} submitted to worker")
            else:
                logger.info(
                    f"Reserved task {task_id} queued at position {position}"
                )
        else:
            logger.warning(f"No worker available for reserved task {task_id}")
