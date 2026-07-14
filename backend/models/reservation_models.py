"""预约数据模型"""

from enum import Enum
from typing import Optional, List, Any
from pydantic import BaseModel
from datetime import date


class ReservationStatus(str, Enum):
    """预约状态枚举"""
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CreateReservationRequest(BaseModel):
    """创建预约请求"""
    prompt: str
    page_count: str = "auto"
    template: str = "ai"
    model: str = "GLM-5.1"
    slot_date: str  # "2026-07-09" 格式
    login_name: str = None
    user_name: str = None
    linked_org_name: str = None


class ReservationResponse(BaseModel):
    """预约响应"""
    id: int = 0
    task_id: str = ""
    slot_date: str
    status: str
    queue_position: int = 0
    message: str = ""
    created_at: float
    login_name: Optional[str] = None
    user_name: Optional[str] = None
    prompt: Optional[str] = None
    model: Optional[str] = None


class DisabledDateResponse(BaseModel):
    """禁约日期响应"""
    id: int
    disabled_date: str
    reason: str = ""
    created_by: str = ""
    created_at: float


class CreateDisabledDateRequest(BaseModel):
    """新增禁约日期请求"""
    date: str  # "2026-07-09" 格式
    reason: str = ""


class DaySchedule(BaseModel):
    """单天的调度配置"""
    slot_limit: Optional[int] = None
    start_hour: Optional[int] = None
    start_day_offset: Optional[int] = None
    end_hour: Optional[int] = None
    end_day_offset: Optional[int] = None
    disabled: bool = False


class DateOverrideInfo(BaseModel):
    """日期覆盖信息"""
    target_date: str
    slot_limit: Optional[int] = None
    start_hour: Optional[int] = None
    start_day_offset: Optional[int] = None
    end_hour: Optional[int] = None
    end_day_offset: Optional[int] = None
    disabled: bool = False
    reason: str = ""


class ScheduleResponse(BaseModel):
    """调度配置完整响应"""
    dow: dict  # {"mon": DaySchedule, ...}
    overrides: list  # [DateOverrideInfo, ...]


class OverrideUpdateItem(BaseModel):
    """单个日期覆盖的更新项（None = 删除覆盖）"""
    slot_limit: Optional[int] = None
    start_hour: Optional[int] = None
    start_day_offset: Optional[int] = None
    end_hour: Optional[int] = None
    end_day_offset: Optional[int] = None
    reason: Optional[str] = None
