"""预约相关 API 路由"""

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
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reservations", tags=["reservations"])


# ─── 预约校验 ───────────────────────────────────────────


def validate_booking(now: datetime) -> dict:
    """验证当前时间能否预约今天

    规则：
      1. 日期未被禁用
      2. 执行窗口尚未打开（now < window_start）
      3. 还有剩余名额

    执行窗口 = slot_date + start_day_offset + start_hour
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

    # 2. 执行窗口是否已打开
    schedule = rs.get_schedule_for_date(today)
    window_start = datetime.combine(today, datetime.min.time()) + timedelta(
        days=schedule["start_day_offset"],
        hours=schedule["start_hour"],
    )
    if now >= window_start:
        return {
            "allowed": False,
            "slot_date": None,
            "max_slots": 0,
            "message": f"今天的执行窗口已打开（{window_start.strftime('%H:%M')}），无法再预约",
        }

    # 3. 名额
    max_slots = schedule["slot_limit"]
    if max_slots <= 0:
        return {
            "allowed": False,
            "slot_date": None,
            "max_slots": 0,
            "message": f"今天暂不开放预约（名额已关闭）",
        }
    used = rs.get_used_slots(today)
    if used >= max_slots:
        return {
            "allowed": False,
            "slot_date": None,
            "max_slots": max_slots,
            "message": f"今天预约名额已满（{used}/{max_slots}）",
        }

    # 构建提示文案
    window_end_dt = datetime.combine(today, datetime.min.time()) + timedelta(
        days=schedule["end_day_offset"],
        hours=schedule["end_hour"],
    )
    msg = (f"预约成功，将在 {window_start.strftime('%m-%d %H:%M')}"
           f" 至 {window_end_dt.strftime('%m-%d %H:%M')} 执行")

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
    """创建预约

    校验流程：时间窗口 -> 禁约日期 -> 名额 -> 用户额度
    """
    # 0. 处理缺省值
    if not login_name:
        login_name = "shanghai"

    # 预约任务只能使用 GLM-5.1 节点
    model = "GLM-5.1"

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

    # 3. 校验 slot_date 是否与规则一致
    expected = booking.get("slot_date")
    if expected and target_date != expected:
        return ReservationResponse(
            id=0, slot_date=slot_date, status="failed",
            message=f"当前时段只能预约 {expected.isoformat()}，不能预约 {slot_date}",
            created_at=time.time(),
        )

    # 4. 校验禁约日期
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

    # 6. 保存上传文件
    file_paths = []
    if files:
        # 先创建临时 task_id 用于文件存储
        import uuid
        temp_task_id = uuid.uuid4().hex[:12]
        from ..services.file import save_uploaded_files
        try:
            await save_uploaded_files(temp_task_id, files)
            # 收集文件路径
            from pathlib import Path
            upload_dir = settings.UPLOAD_DIR / temp_task_id
            if upload_dir.exists():
                file_paths = [str(f) for f in upload_dir.iterdir() if f.is_file()]
                file_paths = [str(p.relative_to(settings.UPLOAD_DIR)) for p in file_paths]
        except Exception as e:
            logger.warning(f"Failed to save files for reservation: {e}")

    # 7. 构建增强提示词
    from ..services.prompt import build_enhanced_prompt
    try:
        enhanced_prompt = build_enhanced_prompt(prompt, page_count, template)
    except ValueError as e:
        return ReservationResponse(
            id=0, slot_date=slot_date, status="failed",
            message=str(e), created_at=time.time(),
        )

    # 8. 创建预约记录
    reservation = rs.create_reservation(
        login_name=login_name,
        user_name=user_name,
        linked_org_name=linked_org_name,
        prompt=prompt,
        enhanced_prompt=enhanced_prompt,
        page_count=page_count,
        template=template,
        model=model,
        slot_date=target_date,
        file_paths=file_paths,
    )

    if not reservation:
        return ReservationResponse(
            id=0, slot_date=slot_date, status="failed",
            message="创建预约失败，请重试",
            created_at=time.time(),
        )

    used_after = rs.get_used_slots(target_date)
    logger.info(
        f"Reservation {reservation['id']} created for {login_name} "
        f"on {target_date} (slot {used_after}/{max_slots})"
    )

    return ReservationResponse(
        id=reservation["id"],
        slot_date=target_date.isoformat(),
        status=reservation["status"],
        queue_position=used_after,  # 当前是第几个预约（近似排队位置）
        message=f"预约成功，您已成功预约 {target_date.isoformat()} 的夜间生成时段，"
                f"（{used_after}/{max_slots}）",
        created_at=reservation["created_at"],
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
    """查询预约记录"""
    if login_name:
        reservations = rs.get_user_reservations(login_name, limit, offset)
    else:
        reservations = []
    return [
        ReservationResponse(
            id=r["id"],
            slot_date=r["slot_date"].isoformat() if hasattr(r["slot_date"], "isoformat") else str(r["slot_date"]),
            status=r["status"],
            queue_position=r.get("queue_position", 0),
            message="",
            created_at=r["created_at"],
            login_name=r.get("login_name"),
            user_name=r.get("user_name"),
            prompt=r.get("prompt"),
            model=r.get("model"),
        )
        for r in reservations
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


@router.delete("/{reservation_id}")
async def cancel_reservation(
    reservation_id: int,
    login_name: str = Query(None),
):
    """取消预约（仅允许 pending 状态的预约被取消）"""
    reservation = rs.get_reservation(reservation_id)
    if not reservation:
        raise HTTPException(404, "预约不存在")

    if reservation["status"] != "pending":
        return {
            "success": False,
            "message": f"预约状态为 {reservation['status']}，无法取消",
        }

    if login_name and reservation.get("login_name") != login_name:
        return {"success": False, "message": "无权取消他人预约"}

    rs.cancel_reservation(reservation_id)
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


# ─── 管理员：预约调度配置（名额 + 执行窗口统一接口） ─────


@router.get("/admin/schedule", tags=["admin"])
async def get_schedule():
    """获取完整的预约调度配置（DOW 默认 + 日期覆盖）"""
    dow = rs.get_all_schedules()
    overrides = rs.get_date_overrides()

    # 格式化返回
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
        date_str = o["target_date"] if isinstance(o.get("target_date"), str) else str(o.get("target_date", ""))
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


@router.put("/admin/schedule", tags=["admin"])
async def update_schedule(body: dict):
    """更新预约调度配置

    支持两种更新类型：
      - "dow": {"fri": {"slot_limit": 50, "disabled": false, ...}}  更新星期默认值
      - "overrides": {"2026-07-17": {...}}       添加/更新日期覆盖
      - "overrides": {"2026-07-17": null}         删除日期覆盖
    """
    now_ts = time.time()
    results = {"updated_dow": [], "updated_overrides": [], "deleted_overrides": []}

    # 更新 DOW 默认
    dow_updates = body.get("dow", {})
    for day_key, cfg in dow_updates.items():
        if isinstance(cfg, dict):
            kw = {k: v for k, v in cfg.items() if v is not None}
            if kw:
                rs.update_schedule(day_key, **kw)
                results["updated_dow"].append(day_key)

    # 更新/删除日期覆盖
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
            cleaned = {}
            ALLOWED_KEYS = ["slot_limit", "start_hour", "start_day_offset", "end_hour", "end_day_offset", "disabled", "reason"]
            for k in ALLOWED_KEYS:
                if k in cfg and cfg[k] is not None:
                    cleaned[k] = int(cfg[k]) if k != "disabled" and k != "reason" else (
                        bool(cfg[k]) if k == "disabled" else str(cfg[k])
                    )
            if cleaned:
                rs.set_date_override(target_date, cleaned)
                results["updated_overrides"].append(date_str)

    return {"success": True, "results": results}


# ─── 管理员：统一日期配置接口 ──────────────────────────


@router.get("/admin/config", tags=["admin"])
async def get_admin_config():
    """获取统一日期配置（DOW 模板 + 日期覆盖）"""
    return await get_schedule()


@router.put("/admin/config", tags=["admin"])
async def update_admin_config(body: dict):
    """更新统一日期配置

    支持两种更新类型：
      - "dow": {"fri": {"slot_limit": 50, "disabled": false, ...}}
      - "dates": {"2026-07-17": {"disabled": true, "reason": "..."}}  添加/更新
      - "dates": {"2026-07-17": null}                                  删除覆盖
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
            date.fromisoformat(date_str)
        except ValueError:
            raise HTTPException(400, f"无效日期格式: {date_str}")

        if cfg is None:
            if rs.delete_config(date_str):
                results["deleted_dates"].append(date_str)
        elif isinstance(cfg, dict):
            cleaned = {k: v for k, v in cfg.items() if v is not None}
            if cleaned:
                rs.upsert_config(date_str, **cleaned)
                results["updated_dates"].append(date_str)

    return {"success": True, "results": results}
