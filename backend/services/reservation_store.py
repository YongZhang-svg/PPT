"""预约存储服务

基于 PostgreSQL，管理预约记录 (reservations) 和预约日期配置 (reservation_date_config) 两张表。

reservation_date_config 一表三用：
  - DOW 模板（date_key = 'mon'..'sun'）：每周默认调度 + 名额
  - 日期覆盖（date_key = '2026-07-17'）：临时调整某天配置
  - 禁约标记：disabled 字段控制新预约入口
"""

import json
import logging
import threading
import time
from datetime import date, datetime, timedelta
from typing import Optional, List, Dict

from ..core.config import settings

logger = logging.getLogger(__name__)

# 懒加载连接池
_pool = None
_local = threading.local()


def _get_pool():
    global _pool
    if _pool is None:
        import psycopg2
        from psycopg2 import pool as pg_pool
        _pool = pg_pool.ThreadedConnectionPool(
            minconn=2,
            maxconn=10,
            dsn=settings.DATABASE_URL,
        )
        logger.info("ReservationStore: PostgreSQL connection pool initialized")
    return _pool


def _get_conn():
    pool = _get_pool()
    if not hasattr(_local, "conn") or _local.conn is None:
        conn = pool.getconn()
        conn.autocommit = True
        _local.conn = conn
        return conn
    if _local.conn.closed:
        try:
            pool.putconn(_local.conn, close=True)
        except Exception:
            pass
        conn = pool.getconn()
        conn.autocommit = True
        _local.conn = conn
        return conn
    try:
        _local.conn.isolation_level
        return _local.conn
    except Exception:
        try:
            pool.putconn(_local.conn, close=True)
        except Exception:
            pass
        conn = pool.getconn()
        conn.autocommit = True
        _local.conn = conn
        return conn


def _get_cursor():
    from psycopg2.extras import RealDictCursor
    return _get_conn().cursor(cursor_factory=RealDictCursor)


def _init_db():
    """初始化预约相关表"""
    with _get_cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS reservations (
                id                  SERIAL PRIMARY KEY,
                login_name          VARCHAR(255) NOT NULL,
                user_name           VARCHAR(255) NOT NULL DEFAULT '',
                linked_org_name     VARCHAR(255) NOT NULL DEFAULT '',
                prompt              TEXT NOT NULL,
                enhanced_prompt     TEXT,
                page_count          VARCHAR(50) DEFAULT 'auto',
                template            VARCHAR(50) DEFAULT 'ai',
                model               VARCHAR(50) DEFAULT 'GLM-5.1',
                file_paths          JSONB DEFAULT '[]'::jsonb,
                status              VARCHAR(50) DEFAULT 'pending',
                slot_date           DATE NOT NULL,
                execution_start     DOUBLE PRECISION,
                execution_end       DOUBLE PRECISION,
                task_ids            JSONB DEFAULT '[]'::jsonb,
                queue_position      INTEGER DEFAULT 0,
                retry_count          INTEGER DEFAULT 0,
                created_at          DOUBLE PRECISION NOT NULL,
                updated_at          DOUBLE PRECISION
            );
        """)
        # 索引
        for idx_sql in [
            "CREATE INDEX IF NOT EXISTS idx_reservations_status ON reservations(status)",
            "CREATE INDEX IF NOT EXISTS idx_reservations_slot_date ON reservations(slot_date)",
            "CREATE INDEX IF NOT EXISTS idx_reservations_login_name ON reservations(login_name)",
            "CREATE INDEX IF NOT EXISTS idx_reservations_slot_status ON reservations(slot_date, status)",
        ]:
            try:
                cur.execute(idx_sql)
            except Exception:
                pass
        # 迁移：新增 retry_count 字段
        try:
            cur.execute(
                "ALTER TABLE reservations ADD COLUMN IF NOT EXISTS retry_count INTEGER DEFAULT 0"
            )
        except Exception:
            pass

        # ── 统一日期配置表（DOW 模板 + 日期覆盖 + 禁约） ──
        cur.execute("""
            CREATE TABLE IF NOT EXISTS reservation_date_config (
                date_key          VARCHAR(20) NOT NULL PRIMARY KEY,
                slot_limit        INTEGER NOT NULL DEFAULT 150,
                start_hour        INTEGER NOT NULL DEFAULT 21,
                start_day_offset  INTEGER NOT NULL DEFAULT 0,
                end_hour          INTEGER NOT NULL DEFAULT 7,
                end_day_offset    INTEGER NOT NULL DEFAULT 1,
                disabled          BOOLEAN NOT NULL DEFAULT FALSE,
                reason            TEXT DEFAULT '',
                updated_at        DOUBLE PRECISION NOT NULL DEFAULT 0
            );
        """)

        # 迁移旧表数据（如有）到新表
        _migrate_old_tables(cur)

        # 写入默认 DOW 配置（不覆盖已有值）
        _DOW_DEFAULTS = [
            ("mon", 150, 21, 0, 7, 1),
            ("tue", 150, 21, 0, 7, 1),
            ("wed", 150, 21, 0, 7, 1),
            ("thu", 150, 21, 0, 7, 1),
            ("fri", 150, 21, 0, 7, 1),
            ("sat", 500, 7, 0, 7, 1),
            ("sun", 500, 7, 0, 7, 1),
        ]
        for row in _DOW_DEFAULTS:
            cur.execute(
                "INSERT INTO reservation_date_config "
                "(date_key, slot_limit, start_hour, start_day_offset, end_hour, end_day_offset, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (date_key) DO NOTHING",
                (row[0], row[1], row[2], row[3], row[4], row[5], time.time())
            )

    logger.info("ReservationStore: tables initialized")


def _migrate_old_tables(cur):
    """从旧表迁移数据到 reservation_date_config（幂等，可重复执行）"""
    try:
        # 从 reservation_schedule 迁移
        cur.execute("""
            INSERT INTO reservation_date_config
                (date_key, slot_limit, start_hour, start_day_offset, end_hour, end_day_offset, updated_at)
            SELECT day_of_week, slot_limit, start_hour, start_day_offset, end_hour, end_day_offset, updated_at
            FROM reservation_schedule
            ON CONFLICT (date_key) DO NOTHING
        """)
    except Exception:
        pass
    try:
        # 从 reservation_date_overrides 迁移
        cur.execute("""
            INSERT INTO reservation_date_config
                (date_key, slot_limit, start_hour, start_day_offset, end_hour, end_day_offset, reason, updated_at)
            SELECT target_date::text, slot_limit, start_hour, start_day_offset, end_hour, end_day_offset, reason, updated_at
            FROM reservation_date_overrides
            ON CONFLICT (date_key) DO NOTHING
        """)
    except Exception:
        pass
    try:
        # 从 reservation_disabled_dates 迁移
        cur.execute("""
            INSERT INTO reservation_date_config
                (date_key, slot_limit, disabled, reason, updated_at)
            SELECT disabled_date::text, 0, TRUE, reason, created_at
            FROM reservation_disabled_dates
            ON CONFLICT (date_key) DO NOTHING
        """)
    except Exception:
        pass


# ─── 预约名额 ─────────────────────────────────────────────


def get_used_slots(slot_date: date) -> int:
    """查询某天已使用的预约名额（排除 cancelled）"""
    with _get_cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) as cnt FROM reservations "
            "WHERE slot_date = %s AND status NOT IN ('cancelled')",
            (slot_date,)
        )
        row = cur.fetchone()
        return row["cnt"] if row else 0


def create_reservation(
    login_name: str,
    user_name: str,
    linked_org_name: str,
    prompt: str,
    enhanced_prompt: str = None,
    page_count: str = "auto",
    template: str = "ai",
    model: str = "GLM-5.1",
    slot_date: date = None,
    file_paths: list = None,
) -> Dict:
    """创建预约记录"""
    now = time.time()
    with _get_cursor() as cur:
        cur.execute(
            """INSERT INTO reservations
               (login_name, user_name, linked_org_name, prompt, enhanced_prompt,
                page_count, template, model, file_paths, status, slot_date, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING *""",
            (login_name, user_name or "", linked_org_name or "",
             prompt, enhanced_prompt, page_count, template, model,
             json.dumps(file_paths or [], ensure_ascii=False),
             "pending", slot_date, now)
        )
        row = cur.fetchone()
        return dict(row) if row else None


def get_reservation(reservation_id: int) -> Optional[Dict]:
    """获取单个预约"""
    with _get_cursor() as cur:
        cur.execute(
            "SELECT * FROM reservations WHERE id = %s", (reservation_id,)
        )
        row = cur.fetchone()
        return dict(row) if row else None


def get_pending_reservations(slot_date: date, limit: int = 15) -> List[Dict]:
    """获取指定日期的待执行预约（按创建时间排序）"""
    with _get_cursor() as cur:
        cur.execute(
            "SELECT * FROM reservations "
            "WHERE slot_date = %s AND status = 'pending' "
            "ORDER BY created_at ASC LIMIT %s",
            (slot_date, limit)
        )
        return [dict(r) for r in cur.fetchall()]


def update_reservation_status(reservation_id: int, status: str, **extra) -> bool:
    """更新预约状态"""
    set_clauses = ["status = %s", "updated_at = %s"]
    values = [status, time.time()]

    for k, v in extra.items():
        if isinstance(v, (list, dict)):
            v = json.dumps(v, ensure_ascii=False)
        set_clauses.append(f"{k} = %s")
        values.append(v)

    values.append(reservation_id)
    sql = f"UPDATE reservations SET {', '.join(set_clauses)} WHERE id = %s"

    with _get_cursor() as cur:
        cur.execute(sql, values)
        return cur.rowcount > 0


def mark_reservation_processing(reservation_id: int) -> bool:
    """标记预约为执行中"""
    return update_reservation_status(
        reservation_id, "processing",
        execution_start=time.time()
    )


def get_user_reservations(login_name: str, limit: int = 50, offset: int = 0) -> List[Dict]:
    """获取用户一周内的预约记录"""
    week_ago = date.today() - timedelta(days=7)
    with _get_cursor() as cur:
        cur.execute(
            "SELECT * FROM reservations "
            "WHERE login_name = %s AND slot_date >= %s "
            "ORDER BY created_at DESC LIMIT %s OFFSET %s",
            (login_name, week_ago, limit, offset)
        )
        return [dict(r) for r in cur.fetchall()]


def cancel_reservation(reservation_id: int, login_name: str = None) -> bool:
    """取消预约（仅允许 pending 状态的预约被取消）"""
    if login_name:
        with _get_cursor() as cur:
            cur.execute(
                "UPDATE reservations SET status = 'cancelled', updated_at = %s "
                "WHERE id = %s AND status = 'pending' AND login_name = %s",
                (time.time(), reservation_id, login_name)
            )
            return cur.rowcount > 0
    else:
        return update_reservation_status(reservation_id, "cancelled")


# ─── 预约日期配置（统一管理 DOW 模板 + 日期覆盖 + 禁约） ──


_DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


_DOW_DEFAULTS_MAP = {
    "mon": {"slot_limit": 150, "start_hour": 21, "start_day_offset": 0, "end_hour": 7, "end_day_offset": 1},
    "tue": {"slot_limit": 150, "start_hour": 21, "start_day_offset": 0, "end_hour": 7, "end_day_offset": 1},
    "wed": {"slot_limit": 150, "start_hour": 21, "start_day_offset": 0, "end_hour": 7, "end_day_offset": 1},
    "thu": {"slot_limit": 150, "start_hour": 21, "start_day_offset": 0, "end_hour": 7, "end_day_offset": 1},
    "fri": {"slot_limit": 150, "start_hour": 21, "start_day_offset": 0, "end_hour": 7, "end_day_offset": 1},
    "sat": {"slot_limit": 500, "start_hour": 7, "start_day_offset": 0, "end_hour": 7, "end_day_offset": 1},
    "sun": {"slot_limit": 500, "start_hour": 7, "start_day_offset": 0, "end_hour": 7, "end_day_offset": 1},
}

_SCHEDULE_FIELDS = ["slot_limit", "start_hour", "start_day_offset", "end_hour", "end_day_offset"]


# ─── 查询 ─────────────────────────────────────────────────


def get_config_for_date(target_date: date) -> dict:
    """获取指定日期的配置（优先使用 date 覆盖，回退 DOW 默认）

    返回字段：date_key, slot_limit, start_hour, start_day_offset,
              end_hour, end_day_offset, disabled, reason
    """
    dow = _DAY_NAMES[target_date.weekday()]
    date_key = target_date.isoformat()

    with _get_cursor() as cur:
        # 先查日期覆盖
        cur.execute("SELECT * FROM reservation_date_config WHERE date_key = %s", (date_key,))
        row = cur.fetchone()
        if row:
            return dict(row)

        # 回退 DOW
        cur.execute("SELECT * FROM reservation_date_config WHERE date_key = %s", (dow,))
        row = cur.fetchone()
        return dict(row) if row else dict(_DOW_DEFAULTS_MAP[dow], date_key=dow, disabled=False, reason="")


# 向后兼容别名
get_schedule_for_date = get_config_for_date


def get_dow_configs() -> dict:
    """获取所有 DOW 配置"""
    result = {}
    with _get_cursor() as cur:
        for dow in _DAY_NAMES:
            cur.execute("SELECT * FROM reservation_date_config WHERE date_key = %s", (dow,))
            row = cur.fetchone()
            result[dow] = dict(row) if row else dict(
                _DOW_DEFAULTS_MAP[dow], date_key=dow, disabled=False, reason=""
            )
    return result


# 向后兼容别名
get_all_schedules = get_dow_configs


def get_date_overrides() -> list:
    """获取所有非 DOW 的日期覆盖"""
    with _get_cursor() as cur:
        cur.execute(
            "SELECT *, date_key as target_date FROM reservation_date_config "
            "WHERE date_key NOT IN ('mon','tue','wed','thu','fri','sat','sun') "
            "ORDER BY date_key DESC"
        )
        return [dict(r) for r in cur.fetchall()]


def is_date_disabled(target_date: date) -> bool:
    """检查某天是否被禁约（disabled 标记）"""
    config = get_config_for_date(target_date)
    return config.get("disabled", False)


# ─── 写入 ─────────────────────────────────────────────────


def upsert_config(date_key: str, **kwargs) -> bool:
    """插入或更新日期配置

    date_key 可以是 'mon'..'sun'（DOW 模板）或 '2026-07-17'（日期覆盖）。
    可设置字段：slot_limit, start_hour, start_day_offset, end_hour,
                end_day_offset, disabled, reason
    """
    set_clauses = []
    values = []

    for key in _SCHEDULE_FIELDS:
        if key in kwargs and kwargs[key] is not None:
            set_clauses.append(f"{key} = %s")
            values.append(int(kwargs[key]))
    if "disabled" in kwargs and kwargs["disabled"] is not None:
        set_clauses.append("disabled = %s")
        values.append(bool(kwargs["disabled"]))
    if "reason" in kwargs and kwargs["reason"] is not None:
        set_clauses.append("reason = %s")
        values.append(str(kwargs["reason"]))

    if not set_clauses:
        return False
    set_clauses.append("updated_at = %s")
    values.append(time.time())

    placeholders = ", ".join(set_clauses)
    values.append(date_key)

    with _get_cursor() as cur:
        cur.execute(
            f"UPDATE reservation_date_config SET {placeholders} WHERE date_key = %s",
            values
        )
        if cur.rowcount == 0:
            # 不存在则插入
            default = _DOW_DEFAULTS_MAP.get(date_key, _DOW_DEFAULTS_MAP["mon"])
            insert_kw = dict(default)
            for key in _SCHEDULE_FIELDS + ["disabled", "reason"]:
                if key in kwargs and kwargs[key] is not None:
                    insert_kw[key] = kwargs[key]
            cur.execute(
                "INSERT INTO reservation_date_config "
                "(date_key, slot_limit, start_hour, start_day_offset, "
                " end_hour, end_day_offset, disabled, reason, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (date_key,
                 int(insert_kw["slot_limit"]),
                 int(insert_kw["start_hour"]),
                 int(insert_kw["start_day_offset"]),
                 int(insert_kw["end_hour"]),
                 int(insert_kw.get("end_day_offset", 1)),
                 bool(insert_kw.get("disabled", False)),
                 str(insert_kw.get("reason", "")),
                 time.time())
            )
        return True


# 向后兼容包装器


def delete_config(date_key: str) -> bool:
    """删除日期配置（仅对非 DOW 行有效）"""
    with _get_cursor() as cur:
        cur.execute(
            "DELETE FROM reservation_date_config "
            "WHERE date_key = %s AND date_key NOT IN "
            "('mon','tue','wed','thu','fri','sat','sun')",
            (date_key,)
        )
        return cur.rowcount > 0


def update_schedule(date_key: str, **kwargs) -> bool:
    """更新 DOW 调度配置（兼容旧接口）"""
    return upsert_config(date_key, **kwargs)


def set_date_override(target_date: date, overrides: dict) -> bool:
    """设置日期覆盖（兼容旧接口）"""
    return upsert_config(target_date.isoformat(), **overrides)


def add_disabled_date(disabled_date: date, reason: str = "", created_by: str = "") -> Optional[Dict]:
    """新增禁约日期（兼容旧接口）"""
    upsert_config(disabled_date.isoformat(), disabled=True, reason=reason or "")
    return {
        "id": 0,
        "disabled_date": disabled_date,
        "reason": reason or "",
        "created_by": created_by or "",
        "created_at": time.time(),
    }


def remove_disabled_date(disabled_date: date) -> bool:
    """移除禁约日期（兼容旧接口）"""
    return delete_config(disabled_date.isoformat())


def remove_date_override(target_date: date) -> bool:
    """移除日期覆盖（兼容旧接口）"""
    return delete_config(target_date.isoformat())


def get_disabled_dates() -> list:
    """获取所有被禁约的日期（兼容旧接口）"""
    with _get_cursor() as cur:
        cur.execute(
            "SELECT date_key as disabled_date, reason, updated_at as created_at "
            "FROM reservation_date_config WHERE disabled = TRUE "
            "AND date_key NOT IN ('mon','tue','wed','thu','fri','sat','sun') "
            "ORDER BY date_key DESC"
        )
        rows = cur.fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["id"] = 0  # 兼容旧接口字段
            d["created_by"] = ""
            result.append(d)
        return result


# ─── 工具方法 ─────────────────────────────────────────────


def get_slot_info(slot_date: date, max_slots: int = None) -> dict:
    """获取某天预约名额信息（含是否被禁用）"""
    if max_slots is None:
        schedule = get_schedule_for_date(slot_date)
        max_slots = schedule["slot_limit"]
    used = get_used_slots(slot_date)
    disabled = is_date_disabled(slot_date)
    return {
        "slot_date": slot_date.isoformat(),
        "used": used,
        "available": max_slots - used,
        "max": max_slots,
        "disabled": disabled,
    }


def sync_status_from_task(task_data: dict):
    """当预约关联的任务进入终态时，同步更新预约状态

    失败时自动重试（最多2次），将预约重置为 pending 让调度器重新拉起。
    """
    if not task_data or not task_data.get("is_reserved"):
        return
    reservation_id = task_data.get("reservation_id")
    if not reservation_id:
        return
    task_status = task_data.get("status", "")
    if task_status in ("completed", "success"):
        update_reservation_status(reservation_id, "completed")
    elif task_status in ("failed", "cancelled"):
        # 获取当前 retry_count，决定是重试还是标记失败
        reservation = get_reservation(reservation_id)
        if reservation:
            retry_count = reservation.get("retry_count", 0)
            if retry_count < 2:
                # 重置为 pending，让调度器重新拉起
                update_reservation_status(
                    reservation_id, "pending",
                    retry_count=retry_count + 1,
                    enhanced_prompt=None,  # 下次重新生成提示词
                )
                logger.info(
                    f"Reservation {reservation_id} failed, retry {retry_count + 1}/2"
                )
                return
        # 超过重试次数，标记为失败
        update_reservation_status(reservation_id, "failed")
        logger.info(f"Reservation {reservation_id} failed after retries exhausted")


def _row_to_dict(row) -> Optional[Dict]:
    if row is None:
        return None
    d = dict(row)
    if d.get("file_paths") is None:
        d["file_paths"] = []
    return d


# 初始化表
_init_db()
