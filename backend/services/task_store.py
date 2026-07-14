"""PostgreSQL 任务存储服务

基于 PostgreSQL，所有 Node 容器通过网络连接同一个数据库实例，
解决 SQLite 无法跨服务器共享的问题。

关键改进：
  1. 多服务器共享：PostgreSQL 是 C/S 架构，天然支持跨服务器
  2. claim_pending：使用 SELECT ... FOR UPDATE SKIP LOCKED 实现无阻塞原子取回
  3. 连接池：psycopg2.ThreadedConnectionPool 自动管理连接复用
"""

import logging
import time
import uuid
import shutil
import threading
import asyncio
from typing import Optional, Dict, List
from pathlib import Path

import psycopg2
from psycopg2 import pool as pg_pool
from psycopg2.extras import RealDictCursor

from ..models.task_models import TaskStatus
from fastapi import UploadFile
from .file import save_uploaded_files

logger = logging.getLogger(__name__)


class TaskStore:
    """基于 PostgreSQL 的任务存储（多节点共享）"""

    def __init__(self, database_url: str = None):
        from ..core.config import settings
        self._database_url = database_url or settings.DATABASE_URL
        self._pool: pg_pool.ThreadedConnectionPool = None
        self._local = threading.local()  # 每线程缓存连接
        self._init_pool()
        self._init_db()

    # ─── 连接池管理 ─────────────────────────────────────

    def _init_pool(self):
        """初始化 PostgreSQL 连接池"""
        self._pool = pg_pool.ThreadedConnectionPool(
            minconn=2,
            maxconn=20,
            dsn=self._database_url,
        )
        logger.info("PostgreSQL connection pool initialized")

    def _get_valid_connection(self):
        """获取有效的数据库连接（自动重连）"""
        if not hasattr(self._local, "conn") or self._local.conn is None:
            # 从未获取过连接
            conn = self._pool.getconn()
            conn.autocommit = True
            self._local.conn = conn
            return conn
        
        if self._local.conn.closed:
            # 连接已关闭，尝试重新获取
            try:
                self._pool.putconn(self._local.conn, close=True)
            except Exception:
                pass
            conn = self._pool.getconn()
            conn.autocommit = True
            self._local.conn = conn
            return conn
        
        # 检查连接是否仍然有效
        try:
            self._local.conn.isolation_level  # 如果连接已断开，会抛出异常
            return self._local.conn
        except Exception:
            # 连接已失效，重新获取
            try:
                self._pool.putconn(self._local.conn, close=True)
            except Exception:
                pass
            conn = self._pool.getconn()
            conn.autocommit = True
            self._local.conn = conn
            return conn

    @property
    def _conn(self):
        """获取当前线程的数据库连接（从池中取，自动复用）"""
        return self._get_valid_connection()

    def _get_cursor(self, cursor_factory=RealDictCursor):
        """获取游标（默认返回 dict-like 行）"""
        return self._conn.cursor(cursor_factory=cursor_factory)

    def _init_db(self):
        """初始化数据库表结构（增量创建，不丢数据）"""
        with self._get_cursor() as cur:
            # 创建表（如已存在则跳过）
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id       TEXT PRIMARY KEY,
                    prompt        TEXT NOT NULL,
                    enhanced_prompt TEXT,
                    page_count    TEXT DEFAULT 'auto',
                    template      TEXT DEFAULT 'ai',
                    model         TEXT DEFAULT 'GLM-5.1',
                    status        TEXT DEFAULT 'pending',
                    created_at    DOUBLE PRECISION NOT NULL,
                    completed_at  DOUBLE PRECISION,
                    pptx_path     TEXT,
                    project_path  TEXT,
                    error         TEXT,
                    message       TEXT,
                    worker_id     TEXT,
                    node_id       TEXT,
                    page_count_int INTEGER DEFAULT 0,
                    queue_position INTEGER DEFAULT 0,
                    started_at    DOUBLE PRECISION,
                    login_name    TEXT,
                    user_name     TEXT,
                    linked_org_name TEXT,
                    file_url      TEXT,
                    svg_urls      JSONB DEFAULT '[]'::jsonb
                );
            """)
            # 增量添加可能缺失的列（兼容旧表）
            for col, col_type in [
                ("enhanced_prompt", "TEXT"),
                ("is_reserved", "BOOLEAN DEFAULT FALSE"),
                ("reservation_id", "INTEGER DEFAULT 0"),
                ("slot_date", "DATE"),
                ("execution_start", "DOUBLE PRECISION"),
                ("execution_end", "DOUBLE PRECISION"),
                ("retry_count", "INTEGER DEFAULT 0"),
            ]:
                try:
                    cur.execute(f"ALTER TABLE tasks ADD COLUMN IF NOT EXISTS {col} {col_type}")
                except Exception:
                    pass  # 旧版 PostgreSQL 不支持 IF NOT EXISTS for column
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at DESC);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_node_id ON tasks(node_id);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_model_status ON tasks(model, status);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_login_name ON tasks(login_name);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_is_reserved_status ON tasks(is_reserved, status);")

            # 新增 slot_date 相关索引
            try:
                cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_slot_date ON tasks(slot_date)")
            except Exception:
                pass
            try:
                cur.execute("CREATE INDEX IF NOT EXISTS idx_tasks_slot_status ON tasks(slot_date, status)")
            except Exception:
                pass

            # 清理旧预约相关表（已合并到 tasks）
            for old_table in ["reservations", "reservation_disabled_dates", "reservation_date_overrides", "reservation_schedule"]:
                try:
                    cur.execute(f"DROP TABLE IF EXISTS {old_table}")
                except Exception:
                    pass

        logger.info("TaskStore initialized: PostgreSQL with queue support")

    # ─── CRUD ─────────────────────────────────────────

    async def create_task(
        self,
        prompt: str,
        enhanced_prompt: str = None,
        page_count: str = "auto",
        template: str = "ai",
        model: str = "GLM-5.1",
        node_id: str = "",
        login_name: str = None,
        user_name: str = None,
        linked_org_name: str = None,
        files: List[UploadFile] = None,
        slot_date = None,
    ) -> Dict:
        """创建新任务并返回任务数据（使用 12 位短 ID，与旧后端保持一致）
        
        先校验保存上传文件，再创建任务
        不符合抛出异常，任务不创建
        
        slot_date: 可选，传入则表示预约任务，status='scheduled'，等待调度器触发
        """
        task_id = uuid.uuid4().hex[:12]
        
        # 先校验并保存文件（不合法则任务不创建）
        if files:
            await save_uploaded_files(task_id, files)
        
        now = time.time()
        is_scheduled = slot_date is not None
        status = "scheduled" if is_scheduled else TaskStatus.PENDING
        message = "预约任务已创建，等待执行窗口" if is_scheduled else "任务已创建"

        with self._get_cursor() as cur:
            cur.execute(
                """INSERT INTO tasks
                   (task_id, prompt, enhanced_prompt, page_count, template, model, status,
                    created_at, message, node_id, login_name, user_name, linked_org_name, slot_date)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   RETURNING *""",
                (task_id, prompt, enhanced_prompt, page_count, template, model,
                 status, now, message, node_id, login_name,
                 user_name, linked_org_name, slot_date),
            )
            task_data = self._row_to_dict(cur.fetchone())

        logger.info(f"Task {task_id} created, login_name={login_name}, slot_date={slot_date}")
        return task_data

    def get_task(self, task_id: str) -> Optional[Dict]:
        """获取任务信息"""
        with self._get_cursor() as cur:
            cur.execute(
                "SELECT * FROM tasks WHERE task_id = %s", (task_id,)
            )
            return self._row_to_dict(cur.fetchone())

    def get_scheduled_tasks(self, slot_date, limit: int = 15) -> List[Dict]:
        """获取指定日期的待执行预约任务（按创建时间排序）"""
        with self._get_cursor() as cur:
            cur.execute(
                "SELECT * FROM tasks "
                "WHERE slot_date = %s AND status = 'scheduled' "
                "ORDER BY created_at ASC LIMIT %s",
                (slot_date, limit)
            )
            return [self._row_to_dict(r) for r in cur.fetchall()]

    def update_task(self, task_id: str, **kwargs) -> bool:
        """更新任务信息"""
        if not kwargs:
            return False

        # 构建动态 UPDATE
        set_clauses = []
        values = []
        for k, v in kwargs.items():
            # 状态枚举转字符串
            if k == "status" and hasattr(v, "value"):
                v = v.value
            # page_count 是保留字段名，映射到 page_count_int
            if k == "page_count":
                k = "page_count_int"
            # JSONB 字段需要序列化
            if isinstance(v, (list, dict)):
                import json
                v = json.dumps(v, ensure_ascii=False)
            set_clauses.append(f"{k} = %s")
            values.append(v)

        values.append(task_id)
        sql_str = f"UPDATE tasks SET {', '.join(set_clauses)} WHERE task_id = %s"

        with self._get_cursor() as cur:
            cur.execute(sql_str, values)
            updated = cur.rowcount > 0

        return updated

    def complete_task_and_deduct_quota(self, task_id: str, **extra_fields):
        """将任务标记为完成并扣减额度（确保只扣一次）

        预约任务（slot_date 非空）不扣月度额度。
        """
        task = self.get_task(task_id)
        if not task:
            return False
        if task.get("status") == "completed":
            return True
        extra_fields["status"] = "completed"
        result = self.update_task(task_id, **extra_fields)
        # 预约任务不扣额度
        if result and task.get("login_name") and task.get("slot_date") is None:
            from .user_store import user_store
            user_store.deduct_remaining(task["login_name"])
        return result

    def list_tasks(self, limit: int = 100) -> List[Dict]:
        """列出所有任务（最新的在前）"""
        with self._get_cursor() as cur:
            cur.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC LIMIT %s",
                (limit,),
            )
            return [self._row_to_dict(r) for r in cur.fetchall()]

    def delete_task(self, task_id: str, cancel_running: bool = True) -> bool:
        """删除任务及所有相关文件"""
        task = self.get_task(task_id)
        if not task:
            return False

        # 取消运行中或排队中的任务
        if cancel_running and task.get("status") in ["running", "pending"]:
            self.update_task(
                task_id,
                status="cancelled",
                message="任务已取消",
            )

        # 删除项目目录
        if task.get("project_path"):
            project_path = Path(task["project_path"])
            if project_path.exists():
                try:
                    shutil.rmtree(project_path)
                    logger.info(f"Deleted project directory: {project_path}")
                except Exception as e:
                    logger.warning(f"Failed to delete project {project_path}: {e}")

        # 删除上传的文件
        from .file import cleanup_upload_dir
        cleanup_upload_dir(task_id)

        # 删除日志文件
        from ..core.config import settings
        log_file = settings.LOG_DIR / f"{task_id}.log"
        if log_file.exists():
            try:
                log_file.unlink()
            except Exception as e:
                logger.warning(f"Failed to delete log {log_file}: {e}")

        # 删除 MinIO 文件
        if task.get("project_path") and task.get("login_name"):
            try:
                from .minio import minio_service
                project_name = Path(task["project_path"]).name
                asyncio.create_task(
                    minio_service.delete_project_files(
                        task["login_name"], project_name
                    )
                )
            except Exception as e:
                logger.warning(f"Failed to delete MinIO files for task {task_id}: {e}")

        # 标记为 deleted（保留 DB 记录，不物理删除）
        self.update_task(task_id, status="deleted")

        logger.info(f"Task {task_id} marked as deleted (files cleaned, DB record kept)")

        # 清理预览缓存
        from .preview import preview_service
        preview_service.clear_cache(task_id)

        return True

    def get_queue_position(self, task_id: str) -> Optional[int]:
        """获取任务在全局队列中的位置（pending 任务排队序号）
        
        返回值：
        - None: 不需要排队（有空闲槽位，或任务不在 pending 状态）
        - 正整数: 在队列中的位置（1-based）
        
        与旧后端 get_position() 保持一致：有空位时返回 None 而不是 0。
        """
        task = self.get_task(task_id)
        if not task:
            return None
        
        # 如果任务已经在运行，不算排队
        if task.get("status") != "pending":
            return None
        
        # 使用 model 字段来查询
        model = task.get("model", "GLM-5.1")
        
        # 检查当前模型是否有空闲槽位
        from ..core.config import settings
        max_concurrent = settings.get_max_concurrent(model)
        
        with self._get_cursor() as cur:
            # 获取当前模型正在运行的任务数
            cur.execute(
                "SELECT COUNT(*) as cnt FROM tasks "
                "WHERE model = %s AND status = 'running'",
                (model,),
            )
            row = cur.fetchone()
            active_count = row["cnt"] if row else 0
            
            # 如果有空位，不需要排队
            if active_count < max_concurrent:
                return None
            
            # 槽位已满，计算排队位置（同模型 pending 任务数量 + 1）
            # 注意：只计算 pending 状态的任务，排除 cancelled 和其他状态
            cur.execute(
                "SELECT COUNT(*) as cnt FROM tasks "
                "WHERE model = %s AND status = 'pending' AND created_at < "
                "(SELECT created_at FROM tasks WHERE task_id = %s)",
                (model, task_id),
            )
            row = cur.fetchone()
            return (row["cnt"] if row else 0) + 1  # 1-based

    def get_model_active_count(self, model: str) -> int:
        """获取指定模型的活跃任务数"""
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) as cnt FROM tasks "
                    "WHERE model = %s AND status = 'running'",
                    (model,),
                )
                row = cur.fetchone()
                return row["cnt"] if row else 0
        except Exception as e:
            logger.warning(f"Failed to query active count for model {model}: {e}")
            return 0

    def get_model_queue_count(self, model: str) -> int:
        """获取指定模型的排队任务数"""
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) as cnt FROM tasks "
                    "WHERE model = %s AND status = 'pending'",
                    (model,),
                )
                row = cur.fetchone()
                return row["cnt"] if row else 0
        except Exception as e:
            logger.warning(f"Failed to query queue count for model {model}: {e}")
            return 0

    def claim_pending_by_model(self, model: str, node_id: str, worker_id: str = "") -> Optional[str]:
        """根据模型取回最早的 pending 任务（多 Node 竞争安全）"""
        conn = self._conn
        original_autocommit = conn.autocommit
        conn.autocommit = False
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                # 按模型锁定 + 取回最早的 pending 任务
                cur.execute(
                    "SELECT task_id FROM tasks "
                    "WHERE model = %s AND status = 'pending' "
                    "ORDER BY CASE WHEN slot_date IS NULL THEN 0 ELSE 1 END, created_at ASC "
                    "LIMIT 1 "
                    "FOR UPDATE SKIP LOCKED",
                    (model,)
                )
                row = cur.fetchone()
                if not row:
                    conn.rollback()
                    return None

                task_id = row["task_id"]
                cur.execute(
                    "UPDATE tasks SET status = 'running', node_id = %s, "
                    "worker_id = %s, message = '任务开始执行', started_at = %s "
                    "WHERE task_id = %s AND status = 'pending'",
                    (node_id, worker_id or node_id, time.time(), task_id),
                )
                if cur.rowcount > 0:
                    conn.commit()
                    logger.info(f"Task {task_id} claimed by node {node_id} for model {model}")
                    return task_id
                else:
                    conn.rollback()
                    return None
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.autocommit = original_autocommit

    def update_queue_position(self, task_id: str, position: int):
        """更新任务的排队位置"""
        self.update_task(task_id, queue_position=position)

    def claim_pending(self, node_id: str, worker_id: str = "") -> Optional[str]:
        """原子取回最早的 pending 任务（优先普通任务）

        使用 PostgreSQL 的 SELECT ... FOR UPDATE SKIP LOCKED：
          - FOR UPDATE: 锁定选中行，防止其他事务修改
          - SKIP LOCKED: 跳过已被其他事务锁定的行（无阻塞）
        优先取回 slot_date=null 的正常任务，再取预约任务。
        """
        conn = self._conn
        # 关闭 autocommit，手动控制事务
        original_autocommit = conn.autocommit
        conn.autocommit = False
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                # 无阻塞锁定 + 取回最早的 pending 任务
                cur.execute(
                    "SELECT task_id FROM tasks "
                    "WHERE status = 'pending' "
                    "ORDER BY CASE WHEN slot_date IS NULL THEN 0 ELSE 1 END, created_at ASC "
                    "LIMIT 1 "
                    "FOR UPDATE SKIP LOCKED"
                )
                row = cur.fetchone()
                if not row:
                    conn.rollback()
                    return None

                task_id = row["task_id"]
                cur.execute(
                    "UPDATE tasks SET status = 'running', node_id = %s, "
                    "worker_id = %s, message = '任务开始执行' "
                    "WHERE task_id = %s AND status = 'pending'",
                    (node_id, worker_id or node_id, task_id),
                )
                if cur.rowcount > 0:
                    conn.commit()
                    logger.info(f"Task {task_id} claimed by node {node_id}")
                    return task_id
                else:
                    conn.rollback()
                    return None
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.autocommit = original_autocommit

    def count_pending(self, is_reserved: bool = None) -> int:
        """统计 pending 任务数
        
        Args:
            is_reserved: 可选，True=只统计预约任务（slot_date非空），
                         False=只统计普通任务（slot_date为空），None=统计全部
        """
        with self._get_cursor() as cur:
            if is_reserved is None:
                cur.execute(
                    "SELECT COUNT(*) as cnt FROM tasks WHERE status = 'pending'"
                )
            elif is_reserved:
                cur.execute(
                    "SELECT COUNT(*) as cnt FROM tasks WHERE status = 'pending' AND slot_date IS NOT NULL"
                )
            else:
                cur.execute(
                    "SELECT COUNT(*) as cnt FROM tasks WHERE status = 'pending' AND slot_date IS NULL"
                )
            row = cur.fetchone()
            return row["cnt"] if row else 0

    def count_reserved_running(self) -> int:
        """统计运行中的预约任务数"""
        with self._get_cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) as cnt FROM tasks WHERE status = 'running' AND slot_date IS NOT NULL"
            )
            row = cur.fetchone()
            return row["cnt"] if row else 0

    def count_user_running_tasks(self, login_name: str) -> int:
        """统计指定用户的运行中任务数（pending + running）"""
        with self._get_cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) as cnt FROM tasks WHERE login_name = %s AND status IN ('pending', 'running')",
                (login_name,)
            )
            row = cur.fetchone()
            return row["cnt"] if row else 0

    def get_running_tasks(self) -> List[Dict]:
        """获取所有 running 状态的任务（用于超时检测）"""
        with self._get_cursor() as cur:
            cur.execute(
                "SELECT * FROM tasks WHERE status = 'running'"
            )
            return [self._row_to_dict(r) for r in cur.fetchall()]
            
    def count_tasks(self) -> int:
        """统计所有任务总数"""
        with self._get_cursor() as cur:
            cur.execute("SELECT COUNT(*) as cnt FROM tasks")
            row = cur.fetchone()
            return row["cnt"] if row else 0

    def sum_page_count(self) -> int:
        """统计所有终态任务（completed/failed/cancelled）的总页数"""
        with self._get_cursor() as cur:
            cur.execute(
                "SELECT COALESCE(SUM(page_count_int), 0) as total FROM tasks "
                "WHERE status NOT IN ('pending', 'running') AND page_count_int > 0"
            )
            row = cur.fetchone()
            return int(row["total"]) if row else 0

    def update_actual_page_count(self, task_id: str) -> bool:
        """从项目目录读取实际 SVG 页数，回写到 page_count_int 字段"""
        from pathlib import Path
        from ..core.config import settings

        task = self.get_task(task_id)
        if not task:
            return False

        project_path = task.get("project_path")
        if not project_path:
            return False

        project_dir = Path(project_path)
        if not project_dir.is_dir():
            return False

        for svg_dir_name in ("svg_output", "svg_final"):
            svg_dir = project_dir / svg_dir_name
            if svg_dir.is_dir():
                actual_count = len(list(svg_dir.glob("*.svg")))
                if actual_count > 0:
                    self.update_task(task_id, page_count=actual_count)
                    return True
        return False

    def count_by_date(self, days: int = 30) -> list[dict]:
        """按日期统计任务数量
        
        Args:
            days: 统计最近多少天的数据
            
        Returns:
            list[dict]: [{date, count, page_count}] 格式的统计结果
        """
        import time
        cutoff_time = time.time() - (days * 24 * 60 * 60)
        
        with self._get_cursor() as cur:
            cur.execute(
                """SELECT DATE(to_timestamp(created_at)) AS date,
                          COUNT(*) AS count,
                          COALESCE(SUM(page_count_int), 0) AS page_count
                   FROM tasks
                   WHERE created_at >= %s
                     AND status NOT IN ('pending', 'running')
                     AND page_count_int > 0
                   GROUP BY date
                   ORDER BY date DESC""",
                (cutoff_time,)
            )
            rows = cur.fetchall()
            
        return [dict(row) for row in rows]


    @staticmethod
    def _row_to_dict(row) -> Optional[Dict]:
        """将 RealDictRow 转换为 dict，字段名与旧内存版一致"""
        if row is None:
            return None
        d = dict(row)
        # 确保 svg_urls 是列表（数据库 NULL 时兜底）
        if d.get("svg_urls") is None:
            d["svg_urls"] = []
        # page_count_int → 覆盖 page_count（整数结果优先于字符串模板参数）
        result_count = d.pop("page_count_int", 0)
        if result_count > 0:
            d["page_count"] = result_count
        # else 保留 DB 中的 page_count 字符串（如 "auto"）
        return d


# 全局单例
task_store = TaskStore()