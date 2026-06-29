"""队列管理服务（基于 PostgreSQL 数据库排队）

双节点模型路由架构：
- 两个模型节点：GLM 和 DeepSeek
- 每个模型有不同的并发限制
- 排队信息存储在数据库中
- 任务根据模型路由到对应节点

排队流程：
  1. 任务创建 → PostgreSQL status='pending'（携带模型信息）
  2. 当前节点有空槽 → 立即执行（status='running'）
  3. 当前节点满载 → 任务留在 pending，返回 queued 状态
  4. 任何节点完成任务后 → 从数据库取回对应模型的最早 pending 任务
  5. SELECT FOR UPDATE SKIP LOCKED 保证无阻塞 + 竞争安全
"""

import logging
import asyncio
from typing import Optional
from ..core.config import settings

logger = logging.getLogger(__name__)


class QueueService:
    """队列管理服务（基于 PostgreSQL 数据库排队）"""

    def __init__(self, max_concurrent: int = None, task_store=None):
        self.max_concurrent = max_concurrent or settings.MAX_CONCURRENT
        self._task_store = task_store  # 延迟注入，避免循环导入
        self._machine_id = settings.MACHINE_ID

    @property
    def task_store(self):
        """延迟获取 task_store 单例，避免循环导入"""
        if self._task_store is None:
            from .task_store import task_store
            self._task_store = task_store
        return self._task_store

    def get_active_count(self, model: str = None) -> int:
        """获取活跃任务数（从 PostgreSQL 查询）
        
        在双节点路由架构中，查询的是特定模型的全局活跃任务数，
        而不是当前节点的活跃任务数（因为任务是按模型路由的，不是按节点）。
        
        Args:
            model: 可选，指定模型查询；如果为 None，则查询所有模型的活跃任务
        """
        try:
            if model:
                # 使用 task_store 的方法查询特定模型的活跃任务数
                return self.task_store.get_model_active_count(model)
            else:
                # 查询所有模型的全局活跃任务数
                with self.task_store._get_cursor() as cur:
                    cur.execute(
                        "SELECT COUNT(*) as cnt FROM tasks "
                        "WHERE status = 'running'",
                    )
                    row = cur.fetchone()
                    return row["cnt"] if row else 0
        except Exception as e:
            logger.warning(f"Failed to query active count: {e}")
            # 查询失败时，根据模型返回对应的并发限制，而不是当前节点的限制
            if model:
                return settings.get_max_concurrent(model)
            return self.max_concurrent

    def can_accept_task(self, model: str = None) -> bool:
        """检查是否可以接受新任务
        
        Args:
            model: 可选，指定模型；如果为 None，则使用当前节点的默认并发限制
        """
        max_concurrent = settings.get_max_concurrent(model)
        active_count = self.get_active_count(model)
        return active_count < max_concurrent

    async def wait_for_slot(self, model: str = None, check_interval: float = 2.0):
        """等待可用槽位
        
        Args:
            model: 可选，指定模型
            check_interval: 检查间隔（秒）
        """
        while not self.can_accept_task(model):
            await asyncio.sleep(check_interval)

    def try_claim_pending(self, model: str = None) -> Optional[str]:
        """尝试取回指定模型的 pending 任务

        当本节点有空闲槽位时调用此方法，从数据库中取回
        对应模型的最早 pending 任务并标记为 running。
        PostgreSQL SELECT FOR UPDATE SKIP LOCKED 保证多节点竞争安全。

        Args:
            model: 可选，指定模型；如果为 None，则尝试取回任意模型的任务

        Returns:
            task_id: 被取回的任务 ID，无可用任务返回 None
        """
        if model:
            # 尝试取回指定模型的任务
            if not self.can_accept_task(model):
                return None
            return self.task_store.claim_pending_by_model(
                model=model,
                node_id=self._machine_id,
                worker_id=self._machine_id,
            )
        else:
            # 兼容旧接口，尝试取回任意模型的任务
            if not self.can_accept_task():
                return None
            return self.task_store.claim_pending(
                node_id=self._machine_id,
                worker_id=self._machine_id,
            )

    def get_status(self, model: str = None) -> dict:
        """获取队列状态
        
        Args:
            model: 可选，指定模型；如果为 None，则返回当前节点的总体状态
        """
        if model:
            max_concurrent = settings.get_max_concurrent(model)
            active = self.get_active_count(model)
            pending = self.task_store.get_model_queue_count(model)
            return {
                "active_count": active,
                "max_concurrent": max_concurrent,
                "available_slots": max_concurrent - active,
                "pending_count": pending,
                "machine_id": self._machine_id,
                "model": model,
            }
        else:
            # 返回总体状态（所有模型）
            active = self.get_active_count()
            pending = self.task_store.count_pending()
            return {
                "active_count": active,
                "max_concurrent": self.max_concurrent,
                "available_slots": self.max_concurrent - active,
                "pending_count": pending,
                "machine_id": self._machine_id,
            }

    def get_queue_position(self, task_id: str) -> Optional[int]:
        """获取任务在队列中的位置
        
        返回值：
        - None: 不需要排队（有空闲槽位，或任务不在 pending 状态）
        - 正整数: 在队列中的位置（1-based）
        """
        return self.task_store.get_queue_position(task_id)

    def is_task_running(self, task_id: str) -> bool:
        """检查任务是否正在运行
        
        Args:
            task_id: 任务 ID
            
        Returns:
            任务是否处于 running 状态
        """
        task = self.task_store.get_task(task_id)
        if not task:
            return False
        return task.get("status") == "running"

    async def release(self, task_id: str):
        """释放任务占用的资源
        
        由于使用数据库队列，任务完成后自动释放槽位。
        此方法保留用于接口兼容性。
        
        Args:
            task_id: 任务 ID
        """
        # 更新任务状态为 completed（如果尚未设置）
        task = self.task_store.get_task(task_id)
        if task and task.get("status") == "running":
            self.task_store.update_task(
                task_id,
                status="completed",
                message="任务执行完成"
            )
        logger.debug(f"Released task {task_id} resources")