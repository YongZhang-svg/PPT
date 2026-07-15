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
    """初始化预约配置表（reservation_date_config）"""
    with _get_cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS reservation_date_config (
                date_key          VARCHAR(20) NOT NULL PRIMARY KEY,
                slot_limit        INTEGER NOT NULL DEFAULT 150,
                start_hour        NUMERIC(5,1) DEFAULT 21,
                start_day_offset  INTEGER DEFAULT 0,
                end_hour          NUMERIC(5,1) DEFAULT 7,
                end_day_offset    INTEGER DEFAULT 1,
                disabled          BOOLEAN NOT NULL DEFAULT FALSE,
                reason            TEXT DEFAULT '',
                updated_at        DOUBLE PRECISION NOT NULL DEFAULT 0
            );
        """)

    logger.info("ReservationStore: table initialized")


# ─── 预约名额 ─────────────────────────────────────────────


def get_used_slots(slot_date: date) -> int:
    """查询某天已使用的预约名额（查询 tasks 表，排除取消/删除）"""
    with _get_cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) as cnt FROM tasks "
            "WHERE slot_date = %s AND status NOT IN ('cancelled', 'deleted')",
            (slot_date,)
        )
        row = cur.fetchone()
        return row["cnt"] if row else 0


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
            if row:
                result[dow] = dict(row)
            else:
                result[dow] = dict(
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
        rows = cur.fetchall()
        return [dict(r) for r in rows]


def is_date_disabled(target_date: date) -> bool:
    """检查某天是否被禁约（disabled 标记）"""
    config = get_config_for_date(target_date)
    return config.get("disabled", False)


# ─── 写入 ─────────────────────────────────────────────────


def upsert_config(date_key: str, **kwargs) -> bool:
    """插入或更新日期配置

    date_key 可以是 'mon'..'sun'（DOW 模板）或 '2026-07-17'（日期覆盖）。
    可设置字段：slot_limit, start_hour, start_day_offset, end_hour, end_day_offset,
               disabled, reason
    """
    set_clauses = []
    values = []

    if "slot_limit" in kwargs and kwargs["slot_limit"] is not None:
        set_clauses.append("slot_limit = %s")
        values.append(int(kwargs["slot_limit"]))
    if "start_hour" in kwargs and kwargs["start_hour"] is not None:
        set_clauses.append("start_hour = %s")
        values.append(float(kwargs["start_hour"]))
    if "start_day_offset" in kwargs and kwargs["start_day_offset"] is not None:
        set_clauses.append("start_day_offset = %s")
        values.append(int(kwargs["start_day_offset"]))
    if "end_hour" in kwargs and kwargs["end_hour"] is not None:
        set_clauses.append("end_hour = %s")
        values.append(float(kwargs["end_hour"]))
    if "end_day_offset" in kwargs and kwargs["end_day_offset"] is not None:
        set_clauses.append("end_day_offset = %s")
        values.append(int(kwargs["end_day_offset"]))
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
                "(date_key, slot_limit, start_hour, start_day_offset, end_hour, end_day_offset, disabled, reason, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (date_key,
                 int(insert_kw.get("slot_limit", 150)),
                 float(insert_kw.get("start_hour", 21)),
                 int(insert_kw.get("start_day_offset", 0)),
                 float(insert_kw.get("end_hour", 7)),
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


# 初始化表
_init_db()
