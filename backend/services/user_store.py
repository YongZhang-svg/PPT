"""用户信息与月度额度存储服务

管理用户用量表 (user_usage)，存储用户身份信息及月度额度，支持额度递减、跨月重置、管理员调整。
"""

import logging
import threading
from typing import Optional

import psycopg2
from psycopg2 import pool as pg_pool
from psycopg2.extras import RealDictCursor

logger = logging.getLogger(__name__)


class UserStore:
    """基于 PostgreSQL 的用户信息与额度存储"""

    def __init__(self, database_url: str = None):
        from ..core.config import settings
        self._database_url = database_url or settings.DATABASE_URL
        self._pool: pg_pool.ThreadedConnectionPool = None
        self._local = threading.local()
        self._init_pool()
        self._init_db()

    # ─── 连接池管理 ─────────────────────────────────────

    def _init_pool(self):
        self._pool = pg_pool.ThreadedConnectionPool(
            minconn=2,
            maxconn=10,
            dsn=self._database_url,
        )
        logger.info("UserStore: PostgreSQL connection pool initialized")

    def _get_valid_connection(self):
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = self._pool.getconn()
            conn.autocommit = True
            self._local.conn = conn
            return conn

        if self._local.conn.closed:
            try:
                self._pool.putconn(self._local.conn, close=True)
            except Exception:
                pass
            conn = self._pool.getconn()
            conn.autocommit = True
            self._local.conn = conn
            return conn

        try:
            self._local.conn.isolation_level
            return self._local.conn
        except Exception:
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
        return self._get_valid_connection()

    def _get_cursor(self, cursor_factory=RealDictCursor):
        return self._conn.cursor(cursor_factory=cursor_factory)

    # ─── 数据库初始化 ──────────────────────────────────

    def _init_db(self):
        """创建 user_usage 表（增量创建，不丢数据）"""
        with self._get_cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS user_usage (
                    login_name            VARCHAR(255) PRIMARY KEY,
                    user_name             VARCHAR(255) NOT NULL DEFAULT '',
                    linked_org_name       VARCHAR(255) NOT NULL DEFAULT '',
                    monthly_limit         INTEGER NOT NULL DEFAULT 5,
                    used_this_month       INTEGER NOT NULL DEFAULT 0,
                    remaining_this_month  INTEGER NOT NULL DEFAULT 5,
                    month_tag             VARCHAR(7) NOT NULL DEFAULT '',
                    updated_at            DOUBLE PRECISION DEFAULT EXTRACT(EPOCH FROM NOW())
                );
            """)
            # 兼容旧 user_usage 表新增的字段
            for col in ["user_name VARCHAR(255) NOT NULL DEFAULT ''",
                       "linked_org_name VARCHAR(255) NOT NULL DEFAULT ''",
                       "remaining_this_month INTEGER NOT NULL DEFAULT 5"]:
                try:
                    cur.execute(f"ALTER TABLE user_usage ADD COLUMN IF NOT EXISTS {col}")
                except Exception:
                    pass
        logger.info("UserStore: user_usage table ready")

    def deduct_remaining(self, login_name: str):
        """任务完成时扣减当月剩余额度 1"""
        with self._get_cursor() as cur:
            cur.execute(
                "UPDATE user_usage SET remaining_this_month = GREATEST(0, remaining_this_month - 1), "
                "used_this_month = used_this_month + 1, "
                "updated_at = EXTRACT(EPOCH FROM NOW()) "
                "WHERE login_name = %s AND remaining_this_month > 0",
                (login_name,)
            )
            if cur.rowcount > 0:
                logger.info("Deducted remaining_this_month for user %s", login_name)

    # ─── 核心方法 ──────────────────────────────────────

    def get_user_usage(self, login_name: str, user_name: str = None, linked_org_name: str = None) -> dict:
        """获取用户月度用量，以 DB 存储的 remaining_this_month 为准

        Returns:
            {"used": int, "remaining": int, "limit": int, "month": str,
             "user_name": str, "linked_org_name": str}
        """
        from datetime import datetime
        current_month = datetime.now().strftime("%Y-%m")

        # 从 tasks 表统计当月 completed 数（仅用于参考）
        with self._get_cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) as cnt FROM tasks "
                "WHERE login_name = %s AND status = 'completed' "
                "AND created_at >= EXTRACT(EPOCH FROM date_trunc('month', CURRENT_TIMESTAMP))",
                (login_name,)
            )
            row = cur.fetchone()
            completed_count = row["cnt"] if row else 0

        # 查询/创建 user 记录
        with self._get_cursor() as cur:
            cur.execute(
                "SELECT user_name, linked_org_name, monthly_limit, remaining_this_month, month_tag "
                "FROM user_usage WHERE login_name = %s",
                (login_name,)
            )
            row = cur.fetchone()
            if row:
                db_user_name = row["user_name"] or ""
                db_linked_org = row["linked_org_name"] or ""
                limit = row["monthly_limit"]
                month = row["month_tag"]
                if month != current_month:
                    # 跨月：重置为总额
                    remaining = limit
                    used = 0
                    cur.execute(
                        "UPDATE user_usage SET remaining_this_month = %s, used_this_month = 0, "
                        "month_tag = %s, updated_at = EXTRACT(EPOCH FROM NOW()) WHERE login_name = %s",
                        (remaining, current_month, login_name)
                    )
                else:
                    # 同月：以 DB 存储的 remaining_this_month 为准
                    remaining = row["remaining_this_month"]
                    used = max(0, limit - remaining)
                    cur.execute(
                        "UPDATE user_usage SET used_this_month = %s, "
                        "updated_at = EXTRACT(EPOCH FROM NOW()) WHERE login_name = %s",
                        (used, login_name)
                    )
                # 如果有新的用户信息传入，同步更新
                if user_name or linked_org_name:
                    updates = []
                    params = []
                    if user_name and user_name != db_user_name:
                        updates.append("user_name = %s")
                        params.append(user_name)
                    if linked_org_name and linked_org_name != db_linked_org:
                        updates.append("linked_org_name = %s")
                        params.append(linked_org_name)
                    if updates:
                        params.append(login_name)
                        cur.execute(
                            f"UPDATE user_usage SET {', '.join(updates)} WHERE login_name = %s",
                            params
                        )
                        db_user_name = user_name or db_user_name
                        db_linked_org = linked_org_name or db_linked_org
            else:
                limit = 5
                remaining = max(0, limit - completed_count)
                used = completed_count
                cur.execute(
                    "INSERT INTO user_usage (login_name, user_name, linked_org_name, monthly_limit, "
                    "remaining_this_month, used_this_month, month_tag) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (login_name, user_name or "", linked_org_name or "",
                     limit, remaining, completed_count, current_month)
                )

        return {
            "used": used,
            "remaining": remaining,
            "limit": limit,
            "month": current_month,
            "login_name": login_name,
            "user_name": user_name if user_name else (db_user_name if row else ""),
            "linked_org_name": linked_org_name if linked_org_name else (db_linked_org if row else ""),
        }

    def update_user_usage(self, login_name: str, monthly_limit: int = None,
                          remaining_this_month: int = None,
                          user_name: str = None, linked_org_name: str = None):
        """管理员接口：调整用户信息与月度额度

        Args:
            login_name: 用户登录名
            monthly_limit: 新的月度上限（不传则不修改）
            remaining_this_month: 新的当月剩余（不传则不修改）
            user_name: 用户姓名（不传则不修改）
            linked_org_name: 所属机构（不传则不修改）
        """
        from datetime import datetime
        current_month = datetime.now().strftime("%Y-%m")
        with self._get_cursor() as cur:
            cur.execute(
                "SELECT 1 FROM user_usage WHERE login_name = %s",
                (login_name,)
            )
            exists = cur.fetchone() is not None

            if exists:
                updates = []
                params = []
                if monthly_limit is not None:
                    if remaining_this_month is None:
                        # 仅修改总额时，按差值调整剩余额度，保持已用量不变
                        cur.execute(
                            "SELECT monthly_limit, remaining_this_month FROM user_usage WHERE login_name = %s",
                            (login_name,)
                        )
                        old = cur.fetchone()
                        if old:
                            delta = monthly_limit - old["monthly_limit"]
                            new_remaining = max(0, old["remaining_this_month"] + delta)
                            updates.append("remaining_this_month = %s")
                            params.append(new_remaining)
                    updates.append("monthly_limit = %s")
                    params.append(monthly_limit)
                if remaining_this_month is not None:
                    updates.append("remaining_this_month = %s")
                    params.append(remaining_this_month)
                if user_name is not None:
                    updates.append("user_name = %s")
                    params.append(user_name)
                if linked_org_name is not None:
                    updates.append("linked_org_name = %s")
                    params.append(linked_org_name)
                if updates:
                    updates.append("updated_at = EXTRACT(EPOCH FROM NOW())")
                    params.append(login_name)
                    cur.execute(
                        f"UPDATE user_usage SET {', '.join(updates)} WHERE login_name = %s",
                        params
                    )
            else:
                cur.execute(
                    "INSERT INTO user_usage (login_name, user_name, linked_org_name, monthly_limit, "
                    "remaining_this_month, used_this_month, month_tag) VALUES (%s, %s, %s, %s, %s, 0, %s)",
                    (login_name,
                     user_name or "",
                     linked_org_name or "",
                     monthly_limit or 5,
                     remaining_this_month or (monthly_limit or 5),
                     current_month)
                )


# 模块级单例
user_store = UserStore()
