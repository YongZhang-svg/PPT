"""预约相关 API 路由

预约数据已合并到 tasks 表（slot_date 非空 = 预约任务），
reservation_store 仅保留日期配置管理功能。
"""

import logging
import time
from datetime import datetime, date, timedelta
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Form, UploadFile, File

from ..models.reservation_models import (
    ReservationResponse, ReservationStatus,
    DisabledDateResponse, CreateDisabledDateRequest,
    DaySchedule, ScheduleResponse, DateOverrideInfo,
)
from ..services import (
    reservation_store as rs,
)
from ..services.task_store import task_store
from ..core.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reservations", tags=["reservations"])

_ALLOWED_CONFIG_KEYS = ["slot_limit", "start_hour", "start_day_offset", "end_hour", "end_day_offset", "disabled", "reason"]


# ─── 预约校验 ───────────────────────────────────────────


def validate_booking(now: datetime) -> dict:
    """验证当前时间能否预约今天

    规则：
      1. 日期未被禁用
      2. 当前时间在预约开放时段内（固定 08:00~17:30）
      3. 还有剩余名额

    执行窗口由调度器通过 start_hour/end_hour 独立控制，与预约准入解耦。
    """
    today = now.date()

    # 1. 是否被禁用
    if rs.is_date_disabled(today):
        return {
            "allowed": False,
            "slot_date": None,
            "max_slots": 0,
            "message": f"{today.isoformat()} 因夜间服务升级，暂停预约",
        }

    # 2. 预约开放时段检查（固定 08:30~19:00）
    current_hour = now.hour + now.minute / 60.0
    if current_hour < 8.5 or current_hour >= 19:
        return {
            "allowed": False,
            "slot_date": None,
            "max_slots": 0,
            "message": "预约开放时间为 08:30~19:00，当前不在开放时段",
        }

    # 3. 名额
    schedule = rs.get_schedule_for_date(today)
    max_slots = schedule["slot_limit"]
    if max_slots <= 0:
        return {
            "allowed": False,
            "slot_date": None,
            "max_slots": 0,
            "message": "今天暂不开放预约（名额已关闭）",
        }
    used = rs.get_used_slots(today)
    if used >= max_slots:
        return {
            "allowed": False,
            "slot_date": None,
            "max_slots": max_slots,
            "message": f"今天预约名额已满（{used}/{max_slots}）",
        }

    # 构建提示文案（显示执行窗口）
    sh = schedule.get("start_hour", 21)
    sdo = schedule.get("start_day_offset", 0)
    eh = schedule.get("end_hour", 7)
    edo = schedule.get("end_day_offset", 1)
    window_start = datetime.combine(today, datetime.min.time()) + timedelta(days=sdo, hours=float(sh))
    window_end = datetime.combine(today, datetime.min.time()) + timedelta(days=edo, hours=float(eh))
    msg = (f"预约成功，将在 {window_start.strftime('%m-%d %H:%M')}"
           f" 至 {window_end.strftime('%m-%d %H:%M')} 执行")

    return {
        "allowed": True,
        "slot_date": today,
        "max_slots": max_slots,
        "message": msg,
    }


def get_max_slots_for_date(target_date: date) -> int:
    """根据日期获取该天的最大预约名额（含 override）"""
    schedule = rs.get_schedule_for_date(target_date)
    return schedule["slot_limit"]


# ─── 预约 CRUD ──────────────────────────────────────────


@router.post("", response_model=ReservationResponse)
async def create_reservation(
    prompt: str = Form(...),
    page_count: str = Form("auto"),
    template: str = Form("ai"),
    model: str = Form("GLM-5.1"),
    slot_date: str = Form(...),
    login_name: str = Form(None),
    user_name: str = Form(None),
    linked_org_name: str = Form(None),
    files: List[UploadFile] = File([]),
):
    """创建预约（直接写入 tasks 表，status='scheduled'）"""
    if not login_name:
        login_name = "shanghai"

    model = "GLM-5.1"  # 预约任务只能使用 GLM-5.1 节点
    now = datetime.now()

    # 1. 校验时间窗口
    booking = validate_booking(now)
    if not booking["allowed"]:
        return ReservationResponse(
            id=0, slot_date=slot_date, status="failed",
            message=booking["message"], created_at=time.time(),
        )

    # 2. 解析 slot_date
    try:
        target_date = date.fromisoformat(slot_date)
    except ValueError:
        return ReservationResponse(
            id=0, slot_date=slot_date, status="failed",
            message=f"日期格式无效: {slot_date}", created_at=time.time(),
        )

    # 3. 校验 slot_date
    expected = booking.get("slot_date")
    if expected and target_date != expected:
        return ReservationResponse(
            id=0, slot_date=slot_date, status="failed",
            message=f"当前时段只能预约 {expected.isoformat()}，不能预约 {slot_date}",
            created_at=time.time(),
        )

    # 4. 校验禁约
    if rs.is_date_disabled(target_date):
        return ReservationResponse(
            id=0, slot_date=slot_date, status="failed",
            message=f"{slot_date} 因夜间服务升级，暂停预约",
            created_at=time.time(),
        )

    # 5. 校验名额
    max_slots = get_max_slots_for_date(target_date)
    used = rs.get_used_slots(target_date)
    if used >= max_slots:
        return ReservationResponse(
            id=0, slot_date=slot_date, status="failed",
            message=f"{slot_date} 预约名额已满（{used}/{max_slots}）",
            created_at=time.time(),
        )

    # 6. 构建增强提示词
    from ..services.prompt import build_enhanced_prompt
    try:
        enhanced_prompt = build_enhanced_prompt(prompt, page_count, template)
    except ValueError as e:
        return ReservationResponse(
            id=0, slot_date=slot_date, status="failed",
            message=str(e), created_at=time.time(),
        )

    # 7. 创建预约任务（写入 tasks，status='scheduled'）
    task_data = await task_store.create_task(
        prompt=prompt,
        enhanced_prompt=enhanced_prompt,
        page_count=page_count,
        template=template,
        model=model,
        login_name=login_name,
        user_name=user_name or "",
        linked_org_name=linked_org_name or "",
        files=files if files else None,
        slot_date=target_date,
    )

    if not task_data:
        return ReservationResponse(
            id=0, slot_date=slot_date, status="failed",
            message="创建预约失败，请重试",
            created_at=time.time(),
        )

    used_after = rs.get_used_slots(target_date)
    logger.info(
        f"Scheduled task {task_data['task_id']} created for {login_name} "
        f"on {target_date} (slot {used_after}/{max_slots})"
    )

    return ReservationResponse(
        id=0,  # 不再使用数字 ID，统一使用 task_id
        slot_date=target_date.isoformat(),
        status=task_data["status"],
        queue_position=used_after,
        message=f"预约成功，您已成功预约 {target_date.isoformat()} 的夜间生成时段，",
        created_at=task_data["created_at"],
        login_name=login_name,
        prompt=prompt,
        model=model,
    )


@router.get("")
async def list_reservations(
    login_name: str = Query(None),
    limit: int = Query(50),
    offset: int = Query(0),
):
    """查询预约记录（查 tasks 表中 slot_date 非空的行）"""
    if not login_name:
        return []

    with task_store._get_cursor() as cur:
        cur.execute(
            "SELECT * FROM tasks "
            "WHERE login_name = %s AND slot_date IS NOT NULL "
            "ORDER BY created_at DESC LIMIT %s OFFSET %s",
            (login_name, limit, offset)
        )
        rows = [task_store._row_to_dict(r) for r in cur.fetchall()]

    return [
        ReservationResponse(
            id=0,
            task_id=r["task_id"],
            slot_date=(
                r["slot_date"].isoformat()
                if hasattr(r.get("slot_date"), "isoformat")
                else str(r.get("slot_date", ""))
            ),
            status=r["status"],
            queue_position=r.get("queue_position", 0),
            message="",
            created_at=r["created_at"],
            login_name=r.get("login_name"),
            user_name=r.get("user_name"),
            prompt=r.get("prompt"),
            model=r.get("model"),
        )
        for r in rows
    ]


@router.get("/slot-info")
async def get_slot_info(slot_date: str = Query(...)):
    """查询某天预约名额信息"""
    try:
        target_date = date.fromisoformat(slot_date)
    except ValueError:
        raise HTTPException(400, f"Invalid date format: {slot_date}")

    max_slots = get_max_slots_for_date(target_date)
    info = rs.get_slot_info(target_date, max_slots)
    return info


@router.delete("/{task_id}")
async def cancel_reservation(
    task_id: str,
    login_name: str = Query(None),
):
    """取消预约（按 task_id 取消 status='scheduled' 或 'pending' 的任务）"""
    task = task_store.get_task(task_id)
    if not task:
        raise HTTPException(404, "预约任务不存在")

    if task.get("slot_date") is None:
        raise HTTPException(400, "该任务不是预约任务")

    if task["status"] not in ("scheduled", "pending"):
        return {
            "success": False,
            "message": f"预约状态为 {task['status']}，无法取消",
        }

    if login_name and task.get("login_name") != login_name:
        return {"success": False, "message": "无权取消他人预约"}

    task_store.update_task(task_id, status="cancelled", message="预约已取消")
    return {"success": True, "message": "预约已取消"}


# ─── 管理员：禁约日期管理 ────────────────────────────────


@router.get("/admin/disabled-dates", tags=["admin"])
async def list_disabled_dates():
    """查询所有禁约日期"""
    dates = rs.get_disabled_dates()
    return [
        DisabledDateResponse(
            id=d["id"],
            disabled_date=d["disabled_date"].isoformat() if hasattr(d["disabled_date"], "isoformat") else str(d["disabled_date"]),
            reason=d.get("reason", ""),
            created_by=d.get("created_by", ""),
            created_at=d["created_at"],
        )
        for d in dates
    ]


@router.post("/admin/disabled-dates", tags=["admin"])
async def add_disabled_date(body: CreateDisabledDateRequest):
    """新增禁约日期"""
    try:
        target_date = date.fromisoformat(body.date)
    except ValueError:
        raise HTTPException(400, f"Invalid date format: {body.date}")

    result = rs.add_disabled_date(target_date, body.reason)
    if not result:
        raise HTTPException(409, f"日期 {body.date} 已被禁用")

    return DisabledDateResponse(
        id=result["id"],
        disabled_date=result["disabled_date"].isoformat(),
        reason=result.get("reason", ""),
        created_by=result.get("created_by", ""),
        created_at=result["created_at"],
    )


@router.delete("/admin/disabled-dates/{date_str}", tags=["admin"])
async def remove_disabled_date(date_str: str):
    """移除禁约日期"""
    try:
        target_date = date.fromisoformat(date_str)
    except ValueError:
        raise HTTPException(400, f"Invalid date format: {date_str}")

    success = rs.remove_disabled_date(target_date)
    if not success:
        raise HTTPException(404, f"日期 {date_str} 未被禁用")

    return {"success": True, "message": f"{date_str} 已解除预约限制"}


# ─── 管理员：预约调度配置 ───────────────────────────────


@router.get("/admin/schedule", tags=["admin"])
async def get_schedule():
    """获取完整的预约调度配置（DOW 默认 + 日期覆盖）"""
    dow = rs.get_all_schedules()
    overrides = rs.get_date_overrides()

    dow_resp = {}
    for k, v in dow.items():
        dow_resp[k] = DaySchedule(
            slot_limit=v.get("slot_limit"),
            start_hour=v.get("start_hour"),
            start_day_offset=v.get("start_day_offset"),
            end_hour=v.get("end_hour"),
            end_day_offset=v.get("end_day_offset"),
            disabled=v.get("disabled", False),
        )

    overrides_resp = []
    for o in overrides:
        date_str = (
            o["target_date"]
            if isinstance(o.get("target_date"), str)
            else str(o.get("target_date", ""))
        )
        overrides_resp.append(DateOverrideInfo(
            target_date=date_str,
            slot_limit=o.get("slot_limit"),
            start_hour=o.get("start_hour"),
            start_day_offset=o.get("start_day_offset"),
            end_hour=o.get("end_hour"),
            end_day_offset=o.get("end_day_offset"),
            disabled=o.get("disabled", False),
            reason=o.get("reason", ""),
        ))

    return ScheduleResponse(dow=dow_resp, overrides=overrides_resp)


@router.post("/admin/schedule", tags=["admin"])
async def update_schedule(body: dict):
    """更新预约调度配置

    支持两种更新类型：
      - "dow": {"fri": {"slot_limit": 50, "disabled": false, ...}}
      - "overrides": {"2026-07-17": {...}}        添加/更新日期覆盖
      - "overrides": {"2026-07-17": null}          删除日期覆盖
    """
    results = {"updated_dow": [], "updated_overrides": [], "deleted_overrides": []}

    dow_updates = body.get("dow", {})
    for day_key, cfg in dow_updates.items():
        if isinstance(cfg, dict):
            kw = {k: v for k, v in cfg.items() if v is not None}
            if kw:
                rs.update_schedule(day_key, **kw)
                results["updated_dow"].append(day_key)

    override_updates = body.get("overrides", {})
    for date_str, cfg in override_updates.items():
        try:
            target_date = date.fromisoformat(date_str)
        except ValueError:
            raise HTTPException(400, f"无效日期格式: {date_str}")

        if cfg is None:
            if rs.remove_date_override(target_date):
                results["deleted_overrides"].append(date_str)
        elif isinstance(cfg, dict):
            cleaned = {k: v for k, v in cfg.items() if k in _ALLOWED_CONFIG_KEYS and v is not None}
            if cleaned:
                rs.set_date_override(target_date, cleaned)
                results["updated_overrides"].append(date_str)

    return {"success": True, "results": results}


# ─── 管理员：统一日期配置接口 ──────────────────────────


@router.get("/admin/config", tags=["admin"])
async def get_admin_config():
    """获取统一日期配置（DOW 模板 + 日期覆盖）"""
    return await get_schedule()


@router.post("/admin/config", tags=["admin"])
async def update_admin_config(body: dict):
    """更新统一日期配置

      - "dow": {"fri": {"slot_limit": 50, ...}}
      - "dates": {"2026-07-17": {"disabled": true, ...}}
      - "dates": {"2026-07-17": null}
    """
    results = {"updated_dow": [], "updated_dates": [], "deleted_dates": []}

    dow_updates = body.get("dow", {})
    for day_key, cfg in dow_updates.items():
        if isinstance(cfg, dict):
            kw = {k: v for k, v in cfg.items() if v is not None}
            if kw:
                rs.upsert_config(day_key, **kw)
                results["updated_dow"].append(day_key)

    date_updates = body.get("dates", {})
    for date_str, cfg in date_updates.items():
        try:
            target_date = date.fromisoformat(date_str)
        except ValueError:
            raise HTTPException(400, f"无效日期格式: {date_str}")

        if cfg is None:
            if rs.delete_config(date_str):
                results["deleted_dates"].append(date_str)
        elif isinstance(cfg, dict):
            cleaned = {k: v for k, v in cfg.items() if k in _ALLOWED_CONFIG_KEYS and v is not None}
            if cleaned:
                rs.upsert_config(date_str, **cleaned)
                results["updated_dates"].append(date_str)

    return {"success": True, "results": results}
