"""WebSocket 相关 API 路由（节点模式）

节点直接管理 WebSocket 连接，通过 ws_manager 直推预览/状态消息。
支持断点续连：前端重连后通过 resume action 恢复历史消息。
"""

import json
import logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..main import ws_manager
from ..services.task_store import task_store

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])

# 没有 WS 连接时，running 任务超过此时间（秒）后自动取消（兜底保护）
RUNNING_TASK_TIMEOUT = 1800  # 30分钟


@router.websocket("/api/ws/{task_id}")
async def websocket_endpoint(websocket: WebSocket, task_id: str):
    """WebSocket 端点，用于实时任务更新（节点直推）"""
    await ws_manager.connect(task_id, websocket)

    try:
        # 发送初始状态
        task = task_store.get_task(task_id)
        if task:
            await ws_manager.send_message(task_id, {
                "type": "status",
                "task_id": task_id,
                "status": task.get("status"),
                "message": f"任务 {task_id} 已连接",
            })

        # 保持连接活跃，接收客户端消息
        while True:
            data = await websocket.receive_text()
            
            # 处理客户端请求
            try:
                request = json.loads(data)
                msg_type = request.get("type")
                action = request.get("action")
                
                # 处理心跳 pong 响应
                if msg_type == "pong":
                    logger.debug(f"Heartbeat pong received for task {task_id}")
                    continue
                
                # 处理客户端 ping 心跳 -> 回复 pong
                if msg_type == "ping":
                    await websocket.send_json({"type": "pong"})
                    continue
                
                # 处理获取状态请求
                if action == "get_status":
                    task = task_store.get_task(task_id)
                    if task:
                        await ws_manager.send_message(task_id, {
                            "type": "status",
                            "task_id": task_id,
                            "status": task.get("status"),
                            "page_count": task.get("page_count", 0),
                            "pptx_path": task.get("pptx_path"),
                        })
                
                # 处理断点续连请求
                elif action == "resume":
                    await _handle_resume(task_id)
                
                # 处理历史日志请求
                elif action == "get_log":
                    await _handle_get_log(task_id)
                    
            except json.JSONDecodeError:
                pass

    except WebSocketDisconnect:
        ws_manager.disconnect(task_id)
        logger.info(f"WebSocket disconnected for task {task_id}")
        # 【断点续连】WebSocket 断开时不再自动取消 running 任务
        # 任务继续在后台执行，前端重连后可恢复
    except Exception as e:
        logger.error(f"WebSocket error for task {task_id}: {e}")
        ws_manager.disconnect(task_id)
        # 同样，异常断开也不取消任务


async def _handle_resume(task_id: str):
    """处理断点续连：回放任务缓冲的所有历史消息"""
    logger.info(f"Handling resume for task {task_id}")
    
    # 1. 先发送当前任务状态
    task = task_store.get_task(task_id)
    if task:
        await ws_manager.send_message(task_id, {
            "type": "status",
            "task_id": task_id,
            "status": task.get("status"),
            "page_count": task.get("page_count", 0),
            "pptx_path": task.get("pptx_path"),
            "message": "连接已恢复，正在回放历史消息...",
        })
    
    # 2. 回放缓冲的所有消息
    buffered = ws_manager.get_buffered_messages(task_id)
    if buffered:
        logger.info(f"Replaying {len(buffered)} buffered messages for task {task_id}")
        for msg in buffered:
            await ws_manager.send_message(task_id, msg)
    else:
        logger.info(f"No buffered messages for task {task_id}")
        await ws_manager.send_message(task_id, {
            "type": "log",
            "task_id": task_id,
            "content": "连接已恢复，任务正在执行中...",
            "is_history": True,
        })


async def _handle_get_log(task_id: str):
    """读取并发送任务的历史日志文件内容"""
    import os
    log_dir = "/home/zhenggong/ppt_agent/logs"
    log_file = os.path.join(log_dir, f"{task_id}.log")
    
    if not os.path.exists(log_file):
        logger.debug(f"No log file found for task {task_id}")
        return
    
    try:
        with open(log_file, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        
        if content.strip():
            # 每 2000 字符分块发送
            chunk_size = 2000
            for i in range(0, len(content), chunk_size):
                chunk = content[i:i + chunk_size]
                await ws_manager.send_message(task_id, {
                    "type": "log",
                    "task_id": task_id,
                    "content": chunk,
                    "is_history": True,
                })
            
            logger.info(f"Sent log file ({len(content)} chars) for task {task_id}")
    except Exception as e:
        logger.warning(f"Failed to read log file for task {task_id}: {e}")


async def _handle_queue_resume(task_id: str):
    """处理排队 WS 断点续连：回放缓冲消息 + 发送当前状态"""
    logger.info(f"Handling queue resume for task {task_id}")
    queue_key = f"queue_{task_id}"
    
    # 1. 回放缓冲的所有排队消息
    buffered = ws_manager.get_buffered_messages(queue_key)
    if buffered:
        logger.info(f"Replaying {len(buffered)} buffered queue messages for task {task_id}")
        for msg in buffered:
            await ws_manager.send_message(queue_key, msg)
    
    # 2. 发送当前任务状态
    task = task_store.get_task(task_id)
    if task:
        status = task.get("status")
        queue_position = task.get("queue_position", 0)
        
        if status == "running":
            await ws_manager.send_message(queue_key, {
                "type": "queue_started",
                "task_id": task_id,
                "message": "轮到您了，正在启动 PPT 生成任务...",
            })
        elif status == "pending" and queue_position > 0:
            await ws_manager.send_message(queue_key, {
                "type": "queue_update",
                "task_id": task_id,
                "position": queue_position,
            })
        elif status == "cancelled":
            await ws_manager.send_message(queue_key, {
                "type": "queue_cancelled",
                "task_id": task_id,
                "reason": "排队已取消",
            })
        else:
            await ws_manager.send_message(queue_key, {
                "type": "queue_connected",
                "task_id": task_id,
                "message": "连接已恢复",
            })


# ========== 队列 WebSocket ==========


@router.websocket("/api/ws/queue/{task_id}")
async def queue_websocket_endpoint(websocket: WebSocket, task_id: str):
    """队列 WebSocket 端点 - 用于接收排队状态更新"""
    await ws_manager.connect(f"queue_{task_id}", websocket)

    try:
        # 发送初始连接成功消息
        await ws_manager.send_message(f"queue_{task_id}", {
            "type": "queue_connected",
            "task_id": task_id,
            "message": "已连接到排队通知服务",
        })

        # 获取当前队列位置
        task = task_store.get_task(task_id)
        if task:
            queue_position = task.get("queue_position", 0)
            if queue_position > 0:
                await ws_manager.send_message(f"queue_{task_id}", {
                    "type": "queue_update",
                    "task_id": task_id,
                    "position": queue_position,
                })

        # 保持连接活跃，接收客户端消息
        while True:
            data = await websocket.receive_text()
            
            # 处理客户端请求
            try:
                request = json.loads(data)
                msg_type = request.get("type")
                action = request.get("action")
                
                # 处理心跳
                if msg_type == "ping":
                    await websocket.send_json({"type": "pong"})
                    continue
                if msg_type == "pong":
                    continue
                
                if action == "get_position":
                    # 重新获取队列位置
                    task = task_store.get_task(task_id)
                    if task:
                        status = task.get("status")
                        queue_position = task.get("queue_position", 0)
                        
                        if status == "running":
                            # 任务已开始执行，通知前端
                            await ws_manager.send_message(f"queue_{task_id}", {
                                "type": "queue_started",
                                "task_id": task_id,
                                "message": "轮到您了，正在启动 PPT 生成任务...",
                            })
                        elif queue_position > 0:
                            await ws_manager.send_message(f"queue_{task_id}", {
                                "type": "queue_update",
                                "task_id": task_id,
                                "position": queue_position,
                            })
                
                # 处理断点续连请求
                elif action == "resume":
                    await _handle_queue_resume(task_id)
                    
            except json.JSONDecodeError:
                pass

    except WebSocketDisconnect:
        logger.info(f"Queue WebSocket disconnected for task {task_id}")
        # 【断点续连】排队 WebSocket 断开时不取消 pending 任务
        # 任务继续在后台排队，前端重连后可恢复
    except Exception as e:
        logger.error(f"Queue WebSocket error for task {task_id}: {e}")
    finally:
        ws_manager.disconnect(f"queue_{task_id}")
        logger.info(f"Queue WebSocket connection closed for task {task_id}")


async def _cancel_task_on_queue_disconnect(task_id: str):
    """队列 WebSocket 断开时取消 pending 任务
    
    当用户关闭页面（队列 WebSocket 断开）时，
    如果任务仍处于 pending 状态，则取消该任务，
    并立即重新计算队列位置，广播给其他客户端。
    """
    try:
        task = task_store.get_task(task_id)
        if not task:
            return
        
        status = task.get("status")
        
        # 只处理 pending 状态的任务
        if status == "pending":
            model = task.get("model", "GLM-5.1")
            
            task_store.update_task(
                task_id,
                status="cancelled",
                error="用户关闭页面，排队已取消",
                message="排队已取消"
            )
            logger.info(f"Task {task_id} cancelled due to queue WebSocket disconnect")
            
            try:
                from ..main import worker
                if worker:
                    await worker._try_pickup_pending(model)
            except Exception as e:
                logger.warning(f"Failed to pickup pending task after queue disconnect: {e}")
            
            try:
                from .tasks import _recalculate_queue_positions
                await _recalculate_queue_positions(model)
            except Exception as e:
                logger.warning(f"Failed to recalculate queue positions: {e}")
            
            logger.info(f"Task {task_id} cleanup completed after queue WebSocket disconnect")
            
    except Exception as e:
        logger.error(f"Failed to cancel task {task_id} on queue disconnect: {e}")
