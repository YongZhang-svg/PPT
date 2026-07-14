"""任务相关 API 路由

对等节点直接处理所有任务 CRUD、WebSocket 连接和预览推送。
无中心调度，WS亲和性(task_id hash)保证请求路由到同一节点。
"""

import asyncio
import logging
import time
import urllib.parse
from pathlib import Path
from typing import List
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Query, Body
from fastapi.responses import FileResponse

from ..models.task_models import TaskResponse, UserQuotaUpdate
from ..services.task_store import task_store
from ..services.user_store import user_store
from ..services.queue import QueueService
from ..services.prompt import is_valid_ppt_request, build_enhanced_prompt
from ..core.config import settings
from ..main import worker, queue_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _task_to_response(task: dict, queue_position: int = 0) -> TaskResponse:
    """将任务数据转换为响应模型"""
    # 处理 page_count，可能是 "auto" 字符串或数字
    page_count = task.get("page_count")
    if page_count is None or page_count == "" or page_count == "auto":
        page_count_int = 0
    else:
        try:
            page_count_int = int(page_count)
        except (ValueError, TypeError):
            page_count_int = 0
    
    return TaskResponse(
        task_id=task.get("task_id", ""),
        prompt=task.get("prompt", ""),
        status=task.get("status", "pending"),
        created_at=float(task.get("created_at", 0)),
        completed_at=float(task["completed_at"]) if task.get("completed_at") else None,
        pptx_path=task.get("pptx_path"),
        project_path=task.get("project_path"),
        page_count=page_count_int,
        error=task.get("error"),
        queue_position=queue_position if queue_position else task.get("queue_position", 0),
        message=task.get("message"),
        worker_id=task.get("worker_id"),
        model=task.get("model", "GLM-5.1"),
        node_id=task.get("node_id"),
        login_name=task.get("login_name"),
        user_name=task.get("user_name"),
        linked_org_name=task.get("linked_org_name"),
        file_url=task.get("file_url"),
        svg_urls=task.get("svg_urls") or None,
    )


def _get_model_queue_status(model: str) -> dict:
    """获取指定模型的队列状态
    
    Returns:
        dict: {
            "model": 模型名称,
            "active_count": 活跃任务数,
            "max_concurrent": 最大并发数,
            "available_slots": 可用槽位数,
            "pending_count": 排队任务数
        }
    """
    from ..core.config import settings
    
    max_concurrent = settings.get_max_concurrent(model)
    active_count = task_store.get_model_active_count(model)
    pending_count = task_store.get_model_queue_count(model)
    
    return {
        "model": model,
        "active_count": active_count,
        "max_concurrent": max_concurrent,
        "available_slots": max_concurrent - active_count,
        "pending_count": pending_count,
    }


@router.post("", response_model=TaskResponse, status_code=201)
async def create_task(
    prompt: str = Form(...),
    page_count: str = Form("auto"),
    template: str = Form("ai"),
    model: str = Form("GLM-5.1"),
    login_name: str = Form(None),
    user_name: str = Form(None),
    linked_org_name: str = Form(None),
    model_url: str = Query(None, alias="model", description="URL查询参数中的模型名称（用于nginx路由）"),
    files: List[UploadFile] = File([]),
):
    """创建新任务（双节点模型路由架构）
    
    支持的模型：
    - GLM-5.1: GLM 模型
    - DeepSeek-V4-Flash: DeepSeek 模型
    
    根据模型参数路由到对应的队列，并检查并发限制。
    如果当前模型已满但另一个模型空闲，会返回提示信息。
    
    login_name 参数说明：
    - 如果前端传递了 login_name，则使用该值
    - 如果未传递 login_name，则默认为 "shanghai" 用户
    """
    # 0. 处理 login_name 默认值（未传递时默认为 shanghai）
    if not login_name:
        login_name = "shanghai"
    
    # 检查单用户并发限制
    all_tasks = task_store.list_tasks(limit=500)
    user_active = [
        t for t in all_tasks
        if t.get("login_name") == login_name
        and t.get("status") in ("running", "pending")
    ]
    if len(user_active) >= settings.MAX_USER_CONCURRENT:
        logger.warning(f"User {login_name} already has {len(user_active)} active tasks, rejecting")
        import time
        return TaskResponse(
            task_id="",
            prompt=prompt,
            status="failed",
            created_at=time.time(),
            message=f"您已有{settings.MAX_USER_CONCURRENT}个任务在后台生成中，请等待任务完成或取消后重试",
            queue_position=0,
            page_count=0,
            model=model,
        )
    
    # 检查月度限额
    usage = user_store.get_user_usage(
        login_name,
        user_name=user_name,
        linked_org_name=linked_org_name,
    )
    if usage["remaining"] <= 0:
        logger.warning(f"User {login_name} has no remaining quota this month")
        import time
        return TaskResponse(
            task_id="",
            prompt=prompt,
            status="failed",
            created_at=time.time(),
            message=f"您本月已完成{usage['used']}次PPT生成，已达到月度限额，请下月再试",
            queue_position=0,
            page_count=0,
            model=model,
        )
    
    # 【调试】打印接收到的 model 和 login_name 参数
    # 优先使用 URL 查询参数（来自 nginx 路由），其次使用 Form 参数
    if model_url and model_url in ["GLM-5.1", "DeepSeek-V4-Flash"]:
        model = model_url
        logger.info(f"[DEBUG] Using model from URL query: '{model}'")
    else:
        logger.info(f"[DEBUG] create_task received model: '{model}'")
    
    # 0. 验证并规范化模型名称
    valid_models = ["GLM-5.1", "DeepSeek-V4-Flash"]
    if model not in valid_models:
        logger.warning(f"Invalid model {model}, defaulting to GLM-5.1")
        model = "GLM-5.1"

    # 1. 验证 PPT 请求
    has_files = len(files) > 0
    is_valid, error_msg = is_valid_ppt_request(prompt, has_files)
    if not is_valid:
        import time
        return TaskResponse(
            task_id="",
            prompt=prompt,
            status="completed",
            created_at=time.time(),
            message=error_msg,
            queue_position=0,
            page_count=0,
            model=model,
        )

    # 2. 检查两个模型的队列状态，用于返回提示信息
    glm_status = _get_model_queue_status("GLM-5.1")
    deepseek_status = _get_model_queue_status("DeepSeek-V4-Flash")
    
    current_model_status = glm_status if model == "GLM-5.1" else deepseek_status
    other_model_status = deepseek_status if model == "GLM-5.1" else glm_status
    
    # 提示信息
    switch_suggestion = ""
    if current_model_status["available_slots"] <= 0 and other_model_status["available_slots"] > 0:
        # 当前模型已满，另一个模型空闲
        other_model_name = other_model_status["model"]
        switch_suggestion = f"当前模型({model})已满，{other_model_name}节点空闲，可切换模型以更快执行"
        logger.info(f"Model {model} full, suggesting switch to {other_model_name}")

    # 3. 构建增强提示词
    try:
        enhanced_prompt = build_enhanced_prompt(prompt, page_count, template)
    except ValueError as e:
        raise HTTPException(400, str(e))

    logger.info(f"Enhanced prompt length: {len(enhanced_prompt)} chars, model: {model}, login_name: {login_name}")

    # 4. 创建任务（先校验文件，再创建记录）
    task_data = await task_store.create_task(
        prompt, enhanced_prompt, page_count, template, model,
        node_id=settings.MACHINE_ID, login_name=login_name,
        user_name=user_name, linked_org_name=linked_org_name,
        files=files
    )
    task_id = task_data["task_id"]

    # 5. 提交到本地 Worker 执行（传入模型参数用于队列管理）
    queue_position = 0
    if worker:
        submitted, position = await worker.submit_task(task_id, model=model)
        queue_position = position
        if not submitted:
            # Worker 满载，标记任务排队
            queue_msg = f"队列满载，等待执行（模型: {model}）"
            if switch_suggestion:
                queue_msg += f" | {switch_suggestion}"
            task_store.update_task(task_id, message=queue_msg)
            logger.warning(f"Task {task_id} queued at position {position} (model: {model})")

    logger.info(f"Task {task_id} created and submitted to local worker (model: {model}, position: {queue_position})")

    # 7. 返回任务信息
    updated_task = task_store.get_task(task_id)
    return _task_to_response(updated_task or task_data, queue_position=queue_position)


@router.get("", response_model=List[TaskResponse])
async def list_tasks():
    """列出所有任务"""
    tasks = task_store.list_tasks()
    return [_task_to_response(t) for t in tasks]


@router.get("/count")
async def get_task_count(days: int = 30):
    """获取任务统计信息
    
    返回：
    - total_count: 任务总数
    - total_page: 已完成任务的总页数
    - daily: 最近N天每天的任务数量
    """
    return {
        "total_count": task_store.count_tasks(),
        "total_page": task_store.sum_page_count(),
        "daily": task_store.count_by_date(days),
    }


@router.get("/user/{login_name}")
async def get_user_history(login_name: str, limit: int = 50, offset: int = 0):
    """获取指定用户的历史任务（排除 deleted，仅返回近一个月）

    预约任务（slot_date 非空）仅 completed 或 failed(retry_count>=2) 时显示。
    """
    from ..models.task_models import UserHistoryResponse

    all_tasks = task_store.list_tasks(limit=500)
    now = time.time()
    one_month_ago = now - 30 * 86400

    user_tasks = []
    for t in all_tasks:
        if t.get("login_name") != login_name:
            continue
        if t.get("status") == "deleted":
            continue
        if (t.get("created_at") or 0) < one_month_ago:
            continue
        # 预约任务：仅 completed 或 failed(retry_count>=2) 才在个人空间展示
        if t.get("slot_date"):
            status = t.get("status")
            if status == "completed":
                pass  # 展示
            elif status == "failed" and (t.get("retry_count") or 0) >= 2:
                pass  # 重试耗尽后展示
            else:
                continue  # scheduled/pending/running/failed(重试未耗尽) 不展示
        user_tasks.append(t)

    user_tasks.sort(key=lambda t: t.get("created_at", 0), reverse=True)

    total = len(user_tasks)
    page = user_tasks[offset:offset + limit]

    return UserHistoryResponse(
        login_name=login_name,
        total=total,
        limit=limit,
        offset=offset,
        tasks=[_task_to_response(t) for t in page],
    )


@router.get("/user/{login_name}/stats")
async def get_user_stats(login_name: str):
    """获取用户使用量统计（完成数 + 删除数，总页数）"""
    all_tasks = task_store.list_tasks(limit=500)
    user_tasks = [
        t for t in all_tasks
        if t.get("login_name") == login_name
        and t.get("status") in ("completed", "deleted")
    ]
    total_count = len(user_tasks)
    total_pages = sum(
        int(t.get("page_count", 0) or 0)
        for t in user_tasks
    )
    return {"login_name": login_name, "total_count": total_count, "total_pages": total_pages}


@router.get("/user/{login_name}/running-count")
async def get_user_running_count(login_name: str):
    """获取用户当前运行中的任务数（pending + running）"""
    count = task_store.count_user_running_tasks(login_name)
    return {"count": count}


@router.get("/user/{login_name}/monthly-completed")
async def get_user_monthly_completed(login_name: str):
    """获取用户当月用量（已用次数 + 月度限额 + 剩余）"""
    usage = user_store.get_user_usage(login_name)
    return usage


@router.post("/admin/user/{login_name}/quota")
async def update_user_quota(login_name: str, body: UserQuotaUpdate = Body(...)):
    """管理员调整用户信息与月度额度
    
    支持只调部分字段，不传则不修改。
    """
    user_store.update_user_usage(
        login_name,
        monthly_limit=body.monthly_limit,
        remaining_this_month=body.remaining_this_month,
        user_name=body.user_name,
        linked_org_name=body.linked_org_name,
    )
    usage = user_store.get_user_usage(login_name)
    return usage


@router.get("/{task_id}/pages")
async def get_pages(task_id: str):
    """返回任务的 SVG 页面排序列表（生成过程中也可用）"""
    from ..models.task_models import PageItem
    from ..services.preview import preview_service
    
    task = task_store.get_task(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    
    # 获取项目路径
    project_path = task.get("project_path")
    if not project_path:
        # 尝试动态查找
        if settings.PROJECTS_ROOT.is_dir():
            for d in settings.PROJECTS_ROOT.iterdir():
                if d.is_dir() and task_id in d.name:
                    project_path = str(d)
                    break
    
    if not project_path:
        return []
    
    # 使用 preview_service 获取页面
    pages = preview_service.get_pages(task_id, project_path)
    
    return [
        PageItem(
            page=page.get("page", i + 1),
            filename=page.get("filename", ""),
            content=page.get("content")
        )
        for i, page in enumerate(pages)
    ]


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(task_id: str):
    """获取任务详情"""
    task = task_store.get_task(task_id)
    if not task:
        raise HTTPException(404, "Task not found")

    return _task_to_response(task)


@router.get("/{task_id}/download")
async def download_pptx(task_id: str):
    """下载生成的 PPTX 文件（含中文文件名处理）"""
    task = task_store.get_task(task_id)
    if not task:
        raise HTTPException(404, "Task not found")

    # 优先使用数据库中保存的 pptx_path
    pptx_path = task.get("pptx_path")

    # 如果数据库中没有或者文件不存在，则动态查找
    if not pptx_path or not Path(pptx_path).is_file():
        logger.warning(f"pptx_path not found or file missing, searching for task {task_id}")

        project_dir = None
        if settings.PROJECTS_ROOT.is_dir():
            for d in settings.PROJECTS_ROOT.iterdir():
                if d.is_dir() and d.name == f"{task_id}":
                    project_dir = d
                    break

        if not project_dir:
            raise HTTPException(404, f"Project directory not found for task {task_id}")

        exports_dir = project_dir / "exports"
        if not exports_dir.is_dir():
            raise HTTPException(404, f"Exports directory not found for task {task_id}")

        pptx_files = sorted(exports_dir.glob("*.pptx"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not pptx_files:
            raise HTTPException(404, f"No PPTX files found for task {task_id}")

        pptx_path = None
        for pf in pptx_files:
            if "_svg" not in pf.name:
                pptx_path = str(pf)
                break

        if not pptx_path:
            pptx_path = str(pptx_files[0])

        logger.info(f"Found PPTX file dynamically: {pptx_path}")

    path = Path(pptx_path)
    if not path.is_file():
        raise HTTPException(404, f"PPTX file not found: {pptx_path}")

    filename = path.name
    encoded_filename = urllib.parse.quote(filename.encode('utf-8'))

    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        filename=filename,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}"
        }
    )


@router.delete("/{task_id}")
async def delete_task(
    task_id: str,
    action: str = "cancel"
):
    """删除或取消任务
    
    - action=cancel（默认）: 仅取消运行中的进程，标记为 cancelled，保留数据和 DB 记录
    - action=delete: 清理 MinIO + 本地文件，从数据库删除
    """
    task = task_store.get_task(task_id)
    if not task:
        raise HTTPException(404, "Task not found")

    was_running = task.get("status") == "running"
    was_active = task.get("status") in ("running", "pending")
    model = task.get("model", "GLM-5.1")

    # 如果任务正在运行，先杀死子进程
    if was_running:
        from ..main import worker
        if worker and worker.agent_service:
            worker.agent_service.cancel_task(task_id)
            logger.info(f"Task {task_id} process killed")

    if action == "delete":
        # 硬删除：清理全部文件 + 数据库
        task_store.delete_task(task_id, cancel_running=True)
        detail_msg = "已从个人空间删除"
    else:
        # 软取消：仅标记取消，保留文件和数据库
        task_store.update_task(
            task_id,
            status="cancelled",
            message="用户取消生成"
        )
        detail_msg = "已取消"

    # 统一处理：先拾取，再重算位置并广播
    if was_active:
        await _pickup_all_pending_tasks(model)
        await _recalculate_queue_positions(model)

    return {"detail": detail_msg}


    # ═══════════════════════════════════════════════════════════════
# 队列相关 API
@router.post("/queue/cancel/{task_id}")
async def cancel_queue(task_id: str, model: str = None):
    """取消排队中的任务
    
    将 pending 状态的任务标记为 cancelled，并删除相关文件。
    如果任务正在运行，则无法取消（需使用 delete_task）。
    
    Args:
        task_id: 任务 ID
        model: 模型名称（支持查询参数和 Form 参数）
        
    Returns:
        取消结果
    """
    # 如果 model 为 None，默认为 GLM-5.1
    if model is None:
        model = "GLM-5.1"
    
    task = task_store.get_task(task_id)
    if not task:
        raise HTTPException(404, "Task not found")
    
    # 检查任务状态
    current_status = task.get("status")
    
    if current_status == "pending":
        # 取消任务
        task_store.update_task(
            task_id,
            status="cancelled",
            message="用户取消排队",
        )
        logger.info(f"Task {task_id} cancelled from queue (model: {model})")
        
        # 删除项目目录（动态查找）
        from ..core.config import settings
        if settings.PROJECTS_ROOT.is_dir():
            for d in settings.PROJECTS_ROOT.iterdir():
                if d.is_dir() and task_id in d.name:
                    try:
                        import shutil
                        shutil.rmtree(d)
                        logger.info(f"Deleted project directory after cancel: {d}")
                    except Exception as e:
                        logger.warning(f"Failed to delete project {d}: {e}")
                    break
        
        # 删除日志文件
        log_file = settings.LOG_DIR / f"{task_id}.log"
        if log_file.exists():
            try:
                log_file.unlink()
                logger.info(f"Deleted log file after cancel: {log_file}")
            except Exception as e:
                logger.warning(f"Failed to delete log {log_file}: {e}")
        
        # 【修复】先尝试拾取任务（如果有空闲槽位），然后再重新计算位置
        # 这样可以避免广播时发送 position=0 的错误
        await _pickup_all_pending_tasks(model)
        
        # 重新计算并更新队列中所有pending任务的位置
        await _recalculate_queue_positions(model)
        
        return {"success": True, "message": "排队已取消"}
    
    elif current_status == "running":
        # 任务正在运行，返回提示
        return {"success": False, "message": "任务正在执行中，无法取消"}
    
    elif current_status == "completed":
        return {"success": False, "message": "任务已完成，无法取消"}
    
    elif current_status == "cancelled":
        return {"success": False, "message": "任务已经取消过了"}
    
    else:
        return {"success": False, "message": f"任务状态异常: {current_status}"}


async def _pickup_all_pending_tasks(model: str):
    """【修复】使用循环取回所有可用的pending任务
    
    当有任务完成或被取消时，可能有多个空闲槽位，
    需要循环尝试取回所有pending任务。
    
    Args:
        model: 模型名称
    """
    from ..main import worker
    
    if not worker:
        return
    
    # 循环取回，直到没有可用槽位或没有pending任务
    max_iterations = settings.get_max_concurrent(model)  # 最多取回并发数个任务
    for _ in range(max_iterations):
        # 尝试取回一个任务
        picked = await worker._try_pickup_pending(model)
        if not picked:
            # 没有取回任务，说明没有可用槽位或没有pending任务
            break
        
        logger.info(f"Picked up pending task for model {model}")


async def _recalculate_queue_positions(model: str):
    """【修复关键】重新计算并更新队列中所有pending任务的位置
    
    当有任务被取消时，需要重新计算后续任务的队列位置，
    并直接更新数据库，然后广播更新消息。
    
    Args:
        model: 模型名称
    """
    try:
        from ..main import ws_manager
        
        # 1. 获取指定模型的所有pending任务（按创建时间排序）
        all_tasks = task_store.list_tasks(limit=500)
        pending_tasks = [
            t for t in all_tasks
            if t.get("model") == model and t.get("status") == "pending"
        ]
        # 按创建时间排序
        pending_tasks.sort(key=lambda t: t.get("created_at", 0))
        
        # 2. 重新计算每个任务的位置并更新数据库
        for idx, task in enumerate(pending_tasks):
            task_id = task.get("task_id")
            new_position = idx + 1  # 位置从1开始
            
            # 更新数据库中的位置
            task_store.update_task(
                task_id,
                queue_position=new_position,
                message=f"排队中（{new_position}）"
            )
            logger.debug(f"Updated task {task_id} queue position to {new_position}")
        
        # 3. 广播更新消息给所有pending任务（添加异常隔离，避免级联影响）
        for idx, task in enumerate(pending_tasks):
            task_id = task.get("task_id")
            if task_id:
                try:
                    # 使用新计算的位置，而不是从task字典中获取的旧值
                    new_position = idx + 1
                    
                    # 通过队列 WebSocket 发送更新
                    await ws_manager.send_message(f"queue_{task_id}", {
                        "type": "queue_update",
                        "task_id": task_id,
                        "position": new_position,
                    })
                    logger.debug(f"Broadcast queue update to task {task_id}: position={new_position}")
                except Exception as e:
                    # 单个连接失败不影响其他连接
                    logger.warning(f"Failed to send queue update to task {task_id}: {e}")
        
        logger.info(f"Recalculated queue positions for model {model}, {len(pending_tasks)} tasks updated")
        
    except Exception as e:
        logger.warning(f"Failed to recalculate queue positions: {e}")


def _get_queue_status_for_model(model: str) -> dict:
    """获取指定模型的队列状态（直接从数据库读取持久化位置）"""
    from ..core.config import settings
    
    all_tasks = task_store.list_tasks(limit=500)
    
    # 过滤指定模型的任务
    pending_tasks = [
        {
            "task_id": t["task_id"],
            "position": t.get("queue_position", 0),
            "status": t["status"],
            "created_at": t["created_at"],
        }
        for t in all_tasks
        if t.get("model") == model and t.get("status") in ["pending", "running"]
    ]
    
    active_count = sum(1 for t in pending_tasks if t["status"] == "running")
    pending_count = sum(1 for t in pending_tasks if t["status"] == "pending")
    max_concurrent = settings.get_max_concurrent(model)
    
    return {
        "model": model,
        "active_count": active_count,
        "max_concurrent": max_concurrent,
        "available_slots": max_concurrent - active_count,
        "pending_count": pending_count,
        "tasks": pending_tasks,
    }


@router.get("/queue/status")
async def get_queue_status(model: str = None):
    """获取队列状态（直接从数据库读取持久化位置）
    
    返回当前队列的详细信息，包括活跃任务数和排队任务数。
    
    Args:
        model: 可选，指定模型查询；如果为 None，则返回所有模型的状态
        
    Returns:
        队列状态信息
    """
    if model:
        return _get_queue_status_for_model(model)
    else:
        # 返回所有模型的状态
        return {
            "GLM-5.1": _get_queue_status_for_model("GLM-5.1"),
            "DeepSeek-V4-Flash": _get_queue_status_for_model("DeepSeek-V4-Flash"),
        }


# ═══════════════════════════════════════════════════════════════
# 日志相关 API
# ═══════════════════════════════════════════════════════════════

import os
from pathlib import Path


@router.get("/{task_id}/log")
async def get_task_log(task_id: str):
    """获取任务的 Agent 进程日志"""
    from ..core.config import settings
    
    # 查找项目目录
    project_dir = None
    if settings.PROJECTS_ROOT.is_dir():
        for d in settings.PROJECTS_ROOT.iterdir():
            if d.is_dir() and task_id in d.name:
                project_dir = d
                break
    
    if not project_dir:
        raise HTTPException(404, "Project directory not found")
    
    # 查找日志文件
    log_file = project_dir / "logs" / f"{task_id}.log"
    if not log_file.is_file():
        # 尝试其他可能的日志位置
        log_file = project_dir / f"{task_id}.log"
    
    if not log_file.is_file():
        raise HTTPException(404, "Log file not found")
    
    with open(log_file, 'r', encoding='utf-8') as f:
        content = f.read()
    
    return {"task_id": task_id, "log": content}


# ═══════════════════════════════════════════════════════════════
# 页面预览相关 API
# ═══════════════════════════════════════════════════════════════


@router.get("/{task_id}/pages/{page}")
async def get_page_svg(task_id: str, page: int):
    """提供单个 SVG 页面文件"""
    from ..services.preview import preview_service
    
    task = task_store.get_task(task_id)
    if not task:
        raise HTTPException(404, "Task not found")

    # 获取项目路径
    project_path = task.get("project_path")
    if not project_path:
        # 尝试动态查找
        if settings.PROJECTS_ROOT.is_dir():
            for d in settings.PROJECTS_ROOT.iterdir():
                if d.is_dir() and task_id in d.name:
                    project_path = str(d)
                    break
    
    if not project_path:
        raise HTTPException(404, "Project directory not found")

    svg_path = preview_service.get_svg_path(task_id, page, project_path)

    if not svg_path or not svg_path.is_file():
        raise HTTPException(404, f"Page {page} SVG not found")

    return FileResponse(svg_path, media_type="image/svg+xml")
