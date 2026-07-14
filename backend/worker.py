"""Worker 服务 - 嵌入式任务执行引擎（双节点模型路由架构）

Node 内嵌 Worker，接收任务后直接执行 oh -p 子进程。
完成后自动尝试从数据库取回对应模型的 pending 任务。
"""

import asyncio
import logging
import time
from typing import Optional

from .core.config import settings
from .services.task_store import TaskStore
from .services.queue import QueueService
from .services.agent import AgentService, _running_processes
from .core.websocket_manager import ConnectionManager
from .models.task_models import TaskStatus

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class Worker:
    """嵌入式 Worker（双节点模型路由架构）

    与 FastAPI 同进程运行，直接执行 oh -p 子进程。
    完成后自动尝试从数据库取回对应模型的 pending 任务。
    """

    def __init__(
        self,
        task_store: TaskStore,
        queue_service: QueueService,
        ws_manager: ConnectionManager,
    ):
        self.task_store = task_store
        self.queue_service = queue_service
        self.ws_manager = ws_manager
        self.active_tasks: set = set()
        self._timeout_checker: Optional[asyncio.Task] = None
        self._minio_cleanup_task: Optional[asyncio.Task] = None

        # 创建 AgentService（不再需要 SandboxPool）
        self.agent_service = AgentService(
            task_store=self.task_store,
            queue_service=self.queue_service,
            ws_manager=self.ws_manager,
        )

        logger.info(f"Worker initialized, MAX_CONCURRENT={settings.MAX_CONCURRENT}")

    async def start(self):
        """延迟启动后台组件"""
        await self.agent_service.start()
        # 启动时清理残留的 pending/running 任务（服务重启导致）
        await self._mark_stale_tasks_as_failed()
        # 修复卡在 processing 但关联任务已结束的预约
        await self._fix_stuck_reservations()

    async def _mark_stale_tasks_as_failed(self):
        """将残留的 pending/running 任务标记为 failed
        
        服务重启后，数据库中仍处于 pending/running 状态的任务
        对应的 worker 进程已经消失，永远不会被处理。
        """
        try:
            all_tasks = self.task_store.list_tasks(limit=1000)
            stale_count = 0
            for task in all_tasks:
                status = task.get("status")
                if status in ("pending", "running"):
                    task_id = task["task_id"]
                    self.task_store.update_task(
                        task_id,
                        status=TaskStatus.FAILED,
                        error="服务重启，任务中断",
                        message="服务重启，任务已中断"
                    )
                    stale_count += 1
                    logger.info(f"Stale task {task_id} (status={status}) marked as failed due to service restart")

                    # 预约任务：同步终态到预约记录
                    try:
                        if task.get("is_reserved"):
                            from .services.reservation_store import sync_status_from_task
                            sync_status_from_task(task)
                    except Exception:
                        pass
            
            if stale_count > 0:
                logger.info(f"Marked {stale_count} stale tasks as failed on startup")
        except Exception as e:
            logger.error(f"Failed to mark stale tasks: {e}")

    async def _fix_stuck_reservations(self):
        """修复卡在 processing 但关联任务已结束的预约"""
        try:
            from .services.reservation_store import sync_status_from_task
            all_tasks = self.task_store.list_tasks(limit=1000)
            fixed = 0
            for task in all_tasks:
                if not task.get("is_reserved"):
                    continue
                reservation_id = task.get("reservation_id")
                if not reservation_id:
                    continue
                task_status = task.get("status", "")
                if task_status in ("completed", "success", "failed", "cancelled"):
                    try:
                        sync_status_from_task(task)
                        fixed += 1
                    except Exception:
                        pass
            if fixed > 0:
                logger.info(f"Fixed {fixed} stuck reservations on startup")
        except Exception as e:
            logger.error(f"Failed to fix stuck reservations: {e}")

    async def start_minio_cleanup(self, interval: int = 86400):
        """启动 MinIO 定期清理（默认每天执行一次，清理 30 天前的文件）"""
        self._minio_cleanup_task = asyncio.create_task(self._clean_minio(interval))

    async def _clean_minio(self, interval: int = 86400):
        """定期清理 MinIO 旧文件"""
        while True:
            try:
                from .services.minio import minio_service
                deleted = await minio_service.clean_old_files(days=30)
                logger.info(f"MinIO cleanup: deleted {deleted} old objects")
            except Exception as e:
                logger.warning(f"MinIO cleanup failed: {e}")
            await asyncio.sleep(interval)

    async def start_timeout_checker(self, interval: int = 300):
        """启动超时检测器，定期检查并处理超时任务
        
        Args:
            interval: 检查间隔（秒），默认 5 分钟
        """
        if self._timeout_checker is not None:
            logger.warning("Timeout checker already running")
            return
        
        self._timeout_checker = asyncio.create_task(self._check_timeouts(interval))
        logger.info(f"Started timeout checker (interval={interval}s)")

    async def stop_timeout_checker(self):
        """停止超时检测器"""
        if self._timeout_checker:
            self._timeout_checker.cancel()
            try:
                await self._timeout_checker
            except asyncio.CancelledError:
                pass
            self._timeout_checker = None
            logger.info("Stopped timeout checker")

    async def _check_timeouts(self, interval: int = 300):
        """定期检查超时任务
        
        Args:
            interval: 检查间隔（秒）
        """
        while True:
            try:
                await self._mark_timeout_tasks()
            except Exception as e:
                logger.error(f"Error checking timeouts: {e}")
            
            await asyncio.sleep(interval)

    async def _mark_timeout_tasks(self):
        """检查并标记超时任务为 failed"""
        try:
            # 获取所有 running 状态的任务
            running_tasks = self.task_store.get_running_tasks()
            current_time = time.time()
            timeout_count = 0
            
            for task in running_tasks:
                task_id = task.get("task_id")
                started_at = task.get("started_at")
                
                if not started_at:
                    continue
                
                # 计算运行时长
                elapsed = current_time - started_at
                
                # 如果超过超时时间
                if elapsed > settings.TASK_TIMEOUT:
                    logger.warning(f"Task {task_id} timed out after {elapsed:.0f}s, marking as failed")
                    
                    # 杀掉运行中的进程
                    proc = _running_processes.get(task_id)
                    if proc and proc.returncode is None:
                        try:
                            proc.kill()
                            logger.info(f"Task {task_id} process killed due to timeout")
                        except Exception as e:
                            logger.error(f"Failed to kill process for task {task_id}: {e}")
                    
                    # 更新任务状态为 failed
                    self.task_store.update_task(
                        task_id,
                        status=TaskStatus.FAILED,
                        error=f"任务执行超时（超过 {settings.TASK_TIMEOUT // 3600} 小时）",
                        message="任务执行超时，已自动终止"
                    )
                    
                    # 通知前端
                    await self.ws_manager.send_message(task_id, {
                        "type": "error",
                        "message": f"任务执行超时（超过 {settings.TASK_TIMEOUT // 3600} 小时），已自动终止"
                    })
                    
                    await self.ws_manager.send_message(task_id, {
                        "type": "task_ended",
                        "task_id": task_id,
                        "reason": "timeout",
                        "message": f"任务执行超时（超过 {settings.TASK_TIMEOUT // 3600} 小时），已自动终止"
                    })

                    # 预约任务：同步终态到预约记录
                    try:
                        task_data = self.task_store.get_task(task_id)
                        if task_data and task_data.get("is_reserved"):
                            from .services.reservation_store import sync_status_from_task
                            sync_status_from_task(task_data)
                    except Exception:
                        pass                    
                    timeout_count += 1
            
            if timeout_count > 0:
                logger.info(f"Marked {timeout_count} tasks as failed due to timeout")
                
        except Exception as e:
            logger.error(f"Error in _mark_timeout_tasks: {e}")

    async def submit_task(self, task_id: str, model: str = None, is_reserved: bool = False) -> tuple[bool, int]:
        """提交任务到本地执行

        如果当前节点有空槽位，立即执行。
        否则任务留在 pending 状态，等待完成后取回。

        Args:
            task_id: 任务 ID
            model: 模型名称
            is_reserved: 是否为预约任务

        Returns:
            (submitted: bool, position: int): 是否成功提交和队列位置
        """
        if not self.queue_service.can_accept_task(model, is_reserved=is_reserved):
            logger.warning(f"Cannot accept task {task_id}: max concurrent reached for model {model}")
            # 获取队列位置
            position = self.queue_service.get_queue_position(task_id)
            # 【关键修复】将队列位置持久化到数据库，防止任务被拾取后位置丢失
            if position and position > 0:
                self.task_store.update_task(task_id, queue_position=position)
                logger.info(f"Task {task_id} queue position saved to DB: {position}")
            return False, position if position else 0

        # 有空闲槽位，立即将任务状态更新为 running
        self.task_store.update_task(
            task_id,
            status="running",
            message="任务开始执行",
            started_at=time.time()
        )

        # 异步执行任务
        task = asyncio.create_task(self._run_task(task_id, model))
        self.active_tasks.add(task)
        task.add_done_callback(self.active_tasks.discard)

        logger.info(f"Task {task_id} submitted to local worker (model: {model})")
        return True, 0

    async def _run_task(self, task_id: str, model: str = None):
        """执行任务并在完成后尝试取回 pending 任务
        
        Args:
            task_id: 任务 ID
            model: 模型名称
        """
        try:
            await self.agent_service.execute_task(task_id, model)
        finally:
            # 完成后尝试从数据库取回对应模型的 pending 任务
            await self._try_pickup_pending(model)

    async def _try_pickup_pending(self, model: str = None):
        """尝试从数据库取回 pending 任务
        
        当本节点有空闲槽位时，从数据库中取回
        对应模型的最早任务并开始执行。
        
        【修复】使用数据库中的活跃任务数判断是否有空闲槽位，
        避免内存 active_tasks 集合未及时更新的问题。
        
        Args:
            model: 模型名称，用于确定取回哪个模型的 pending 任务
        """
        # 【修复】从数据库查询当前活跃任务数（更准确）
        max_concurrent = settings.get_max_concurrent(model)
        
        if model:
            active_count = self.task_store.get_model_active_count(model)
        else:
            # 如果没有指定 model，查询总活跃数
            active_count = sum(
                self.task_store.get_model_active_count(m)
                for m in ["GLM-5.1", "DeepSeek-V4-Flash"]
            )
        
        if active_count >= max_concurrent:
            logger.info(f"Database shows {active_count}/{max_concurrent} active for model {model}, skipping pickup")
            return
        
        claimed_id = self.queue_service.try_claim_pending(model)
        if claimed_id:
            logger.info(f"Claimed pending task {claimed_id} from database (model: {model})")
            
            # 更新任务状态为 running，并将队列位置设为0（表示不再排队）
            self.task_store.update_task(
                claimed_id,
                status="running",
                message="任务开始执行",
                started_at=time.time(),
                queue_position=0  # 明确设置为0，表示已离开队列
            )
            
            # 发送 queue_started 消息，通知前端任务从队列中开始执行
            # 通过队列 WebSocket 发送（使用 queue_ 前缀的连接）
            await self.ws_manager.send_message(f"queue_{claimed_id}", {
                "type": "queue_started",
                "task_id": claimed_id,
                "message": "轮到您了，正在启动 PPT 生成任务..."
            })
            
            # 【修复 Bug 2】任务被拾取后，重新计算其他 pending 任务的队列位置
            await self._recalculate_and_broadcast_queue(model)
            
            task = asyncio.create_task(self._run_task(claimed_id, model))
            self.active_tasks.add(task)
            task.add_done_callback(self.active_tasks.discard)
        else:
            logger.debug(f"No pending tasks for model {model} in database")

    async def notify_queue_changed(self):
        """通知队列变化
        
        当有任务状态变化时（如完成、取消等），
        通知所有连接的客户端更新队列信息。
        """
        # 广播队列状态变化消息
        if self.ws_manager:
            await self.ws_manager.broadcast({
                "type": "queue_changed",
                "message": "队列状态已更新",
            })
            logger.debug("Broadcasted queue_changed notification")

    async def _recalculate_and_broadcast_queue(self, model: str):
        """重新计算并广播队列位置
        
        当有任务被拾取（从 pending 变为 running）时，
        需要重新计算其他 pending 任务的队列位置，
        并通过 WebSocket 广播更新给前端。
        
        Args:
            model: 模型名称
        """
        try:
            # 调用 tasks.py 中的函数来重新计算队列位置
            from .api.tasks import _recalculate_queue_positions
            await _recalculate_queue_positions(model)
            logger.info(f"Recalculated and broadcasted queue positions for model {model}")
        except Exception as e:
            logger.warning(f"Failed to recalculate queue positions: {e}")

    async def shutdown(self):
        """关闭 Worker，清理资源"""
        logger.info("Worker shutting down...")
        
        # 停止超时检测器
        await self.stop_timeout_checker()
        
        # 取消所有正在执行的任务
        for task in list(self.active_tasks):
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        
        logger.info("Worker shutdown complete")