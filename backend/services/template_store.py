"""模板存储服务（独立的数据库连接）

负责模板目录表、模板权限表、用户个人模板表的 CRUD 操作，
与 task_store.py 拆分，保持代码职责清晰。
"""

import logging
import threading
from typing import Optional, Dict, List

from psycopg2 import pool as pg_pool
from psycopg2.extras import RealDictCursor

logger = logging.getLogger(__name__)


class TemplateStore:
    """基于 PostgreSQL 的模板存储"""

    def __init__(self, database_url: str = None):
        from ..core.config import settings
        self._database_url = database_url or settings.DATABASE_URL
        self._pool: pg_pool.ThreadedConnectionPool = None
        self._local = threading.local()
        self._init_pool()
        self._init_db()

    # ─── 连接池管理 ─────────────────────────────────────

    def _init_pool(self):
        """初始化 PostgreSQL 连接池"""
        self._pool = pg_pool.ThreadedConnectionPool(
            minconn=2,
            maxconn=10,
            dsn=self._database_url,
        )
        logger.info("TemplateStore PostgreSQL connection pool initialized")

    def _get_valid_connection(self):
        """获取有效的数据库连接（自动重连）"""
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

    # ─── 初始化表结构 ───────────────────────────────────

    def _init_db(self):
        """初始化模板相关表结构"""
        with self._get_cursor() as cur:
            # 公共模板目录表（平台内置模板，granted_users 控制权限）
            cur.execute("""
                CREATE TABLE IF NOT EXISTS templates (
                    id            TEXT PRIMARY KEY,
                    name          TEXT NOT NULL,
                    tag           TEXT DEFAULT '',
                    public        BOOLEAN DEFAULT TRUE,
                    file_url      TEXT DEFAULT '',
                    granted_users TEXT[] DEFAULT '{}',
                    created_at    DOUBLE PRECISION NOT NULL,
                    updated_at    DOUBLE PRECISION NOT NULL
                );
            """)
            # 兼容已有数据库：补充列和索引
            cur.execute("ALTER TABLE templates ADD COLUMN IF NOT EXISTS tag TEXT DEFAULT ''")
            cur.execute("ALTER TABLE templates ADD COLUMN IF NOT EXISTS granted_users TEXT[] DEFAULT '{}'")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_templates_granted ON templates USING GIN (granted_users)")
            cur.execute("DROP TABLE IF EXISTS template_permissions")

            # 个人模板表（用户上传，login_name 区分归属）
            cur.execute("""
                CREATE TABLE IF NOT EXISTS user_templates (
                    id            TEXT PRIMARY KEY,
                    name          TEXT NOT NULL,
                    login_name    TEXT NOT NULL,
                    file_url      TEXT NOT NULL,
                    created_at    DOUBLE PRECISION NOT NULL,
                    updated_at    DOUBLE PRECISION NOT NULL
                );
            """)
            cur.execute("CREATE INDEX IF NOT EXISTS idx_ut_login ON user_templates(login_name)")

        logger.info("TemplateStore initialized: templates + user_templates")

        # 种子内置模板
        self._seed_builtin_templates()

    # ─── 内置模板种子 ───────────────────────────────────

    def _seed_builtin_templates(self):
        """种子内置模板（启动时自动执行，幂等）"""
        import time
        now = time.time()
        builtins = [
            ("ai",       "智能通用",     "通用", True,  ["all"], now, now),
            ("bocomm",   "交通银行模板", "汇报", True,  ["all"], now, now),
            ("v2_bocom", "银行营销宣讲", "汇报", True,  ["all"], now, now),
            ("v3_bocom", "银行内部培训", "汇报", True,  ["all"], now, now),
            ("v4_bocom", "银行项目方案", "汇报", True,  ["all"], now, now),
            ("v5_bocom", "银行数据经营", "汇报", True,  ["all"], now, now),
            ("party",    "党建",         "党建", True,  [],    now, now),
        ]
        with self._get_cursor() as cur:
            for row in builtins:
                cur.execute(
                    """INSERT INTO templates (id, name, tag, public, granted_users, created_at, updated_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT (id) DO NOTHING""",
                    row
                )
            # 兼容已有数据：为通用/汇报模板补全 granted_users=['all']
            cur.execute(
                """UPDATE templates SET granted_users = '{all}'
                   WHERE id IN ('ai','bocomm','v2_bocom','v3_bocom','v4_bocom','v5_bocom')
                     AND (granted_users IS NULL
                          OR array_length(granted_users, 1) IS NULL
                          OR granted_users = '{}')"""
            )
        logger.info(f"Seeded {len(builtins)} built-in templates")

    # ─── 模板目录 CRUD ─────────────────────────────────

    def get_all_templates(self) -> List[Dict]:
        """获取所有模板"""
        with self._get_cursor() as cur:
            cur.execute("SELECT * FROM templates ORDER BY created_at ASC")
            return [dict(row) for row in cur.fetchall()]

    def get_template(self, template_id: str) -> Optional[Dict]:
        """获取单个模板"""
        with self._get_cursor() as cur:
            cur.execute("SELECT * FROM templates WHERE id = %s", (template_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def create_template(self, template_id: str, name: str, tag: str = "",
                         public: bool = True, file_url: str = "") -> Optional[Dict]:
        """创建公共模板（管理员用）"""
        import time
        now = time.time()
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    """INSERT INTO templates
                       (id, name, tag, public, file_url, created_at, updated_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)
                       RETURNING *""",
                    (template_id, name, tag, public, file_url, now, now)
                )
                row = cur.fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"Failed to create template: {e}")
            return None

    def update_template(self, template_id: str, **kwargs) -> bool:
        """更新模板信息（管理员用，如设为公共）"""
        if not kwargs:
            return False
        import time
        set_clauses = []
        values = []
        for k, v in kwargs.items():
            set_clauses.append(f"{k} = %s")
            values.append(v)
        set_clauses.append("updated_at = %s")
        values.append(time.time())
        values.append(template_id)
        sql = f"UPDATE templates SET {', '.join(set_clauses)} WHERE id = %s"
        try:
            with self._get_cursor() as cur:
                cur.execute(sql, values)
                return cur.rowcount > 0
        except Exception as e:
            logger.error(f"Failed to update template {template_id}: {e}")
            return False

    # ─── 模板权限管理（基于 granted_users 数组） ────────

    def grant_template_permission(self, login_name: str, template_key: str) -> bool:
        """授予用户模板访问权限"""
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    """UPDATE templates
                       SET granted_users = array_append(granted_users, %s),
                           updated_at = extract(epoch from now())
                       WHERE id = %s AND NOT (%s = ANY(granted_users))""",
                    (login_name, template_key, login_name)
                )
                return cur.rowcount > 0
        except Exception as e:
            logger.error(f"Failed to grant template permission: {e}")
            return False

    def revoke_template_permission(self, login_name: str, template_key: str) -> bool:
        """撤销用户模板访问权限"""
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    """UPDATE templates
                       SET granted_users = array_remove(granted_users, %s),
                           updated_at = extract(epoch from now())
                       WHERE id = %s""",
                    (login_name, template_key)
                )
                return cur.rowcount > 0
        except Exception as e:
            logger.error(f"Failed to revoke template permission: {e}")
            return False

    def get_accessible_templates(self, login_name: str) -> List[Dict]:
        """获取用户可访问的平台模板（公共模板区展示）

        规则：granted_users 为空/Null 表示不开放；
              'all' 表示全员可见；
              包含 login_name 表示该用户被授权可见。
        """
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    """SELECT * FROM templates
                       WHERE public = TRUE
                         AND ('all' = ANY(granted_users)
                              OR %s = ANY(granted_users))
                       ORDER BY created_at ASC""",
                    (login_name,)
                )
                return [dict(row) for row in cur.fetchall()]
        except Exception as e:
            logger.error(f"Failed to get accessible templates: {e}")
            return []

    def get_personal_templates(self, login_name: str) -> List[Dict]:
        """获取用户的个人模板"""
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    "SELECT * FROM user_templates WHERE login_name = %s ORDER BY created_at DESC",
                    (login_name,)
                )
                return [dict(row) for row in cur.fetchall()]
        except Exception as e:
            logger.error(f"Failed to get personal templates: {e}")
            return []

    def get_user_template(self, template_id: str) -> Optional[Dict]:
        """获取单个个人模板"""
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    "SELECT * FROM user_templates WHERE id = %s",
                    (template_id,)
                )
                row = cur.fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"Failed to get user template: {e}")
            return None

    def create_user_template(self, template_id: str, name: str,
                              login_name: str, file_url: str) -> Optional[Dict]:
        """创建个人模板记录"""
        import time
        now = time.time()
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    """INSERT INTO user_templates
                       (id, name, login_name, file_url, created_at, updated_at)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       RETURNING *""",
                    (template_id, name, login_name, file_url, now, now)
                )
                row = cur.fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"Failed to create user template: {e}")
            return None

    def delete_user_template(self, template_id: str, login_name: str) -> bool:
        """删除个人模板（校验所属用户）"""
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    "DELETE FROM user_templates WHERE id = %s AND login_name = %s",
                    (template_id, login_name)
                )
                return cur.rowcount > 0
        except Exception as e:
            logger.error(f"Failed to delete user template: {e}")
            return False

    def get_user_template_keys(self, login_name: str) -> List[str]:
        """获取用户被授予特定权限的模板 key（排除公共的 'all'）"""
        try:
            with self._get_cursor() as cur:
                cur.execute(
                    """SELECT id FROM templates
                       WHERE %s = ANY(granted_users)
                         AND NOT ('all' = ANY(granted_users))
                       ORDER BY created_at""",
                    (login_name,)
                )
                return [row["id"] for row in cur.fetchall()]
        except Exception as e:
            logger.error(f"Failed to get user template keys: {e}")
            return []


# 全局单例
template_store = TemplateStore()
