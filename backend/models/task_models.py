"""任务数据模型"""

from enum import Enum
from typing import Optional, List, Any
from pydantic import BaseModel


class TaskStatus(str, Enum):
    """任务状态枚举"""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    DELETED = "deleted"


class CreateTaskRequest(BaseModel):
    """创建任务请求"""
    prompt: str
    page_count: str = "auto"
    template: str = "ai"
    model: str = "GLM-5.1"


class TaskResponse(BaseModel):
    """任务响应"""
    task_id: str
    prompt: str
    status: str
    created_at: float
    completed_at: Optional[float] = None
    pptx_path: Optional[str] = None
    project_path: Optional[str] = None
    page_count: int = 0
    error: Optional[str] = None
    queue_position: int = 0
    message: Optional[str] = None
    worker_id: Optional[str] = None
    model: str = "GLM-5.1"
    node_id: Optional[str] = None
    login_name: Optional[str] = None
    user_name: Optional[str] = None
    linked_org_name: Optional[str] = None
    file_url: Optional[str] = None
    svg_urls: Optional[List[Any]] = None


class PageItem(BaseModel):
    """页面项"""
    page: int
    filename: str
    content: Optional[str] = None


class QueueStatus(BaseModel):
    """队列状态"""
    active_count: int
    max_concurrent: int
    queue_length: int
    available_slots: int


class UserHistoryResponse(BaseModel):
    """用户历史响应"""
    login_name: str
    total: int
    limit: int
    offset: int
    tasks: list


class UserQuotaUpdate(BaseModel):
    """管理员调整用户额度请求体"""
    monthly_limit: Optional[int] = None
    remaining_this_month: Optional[int] = None
    user_name: Optional[str] = None
    linked_org_name: Optional[str] = None
