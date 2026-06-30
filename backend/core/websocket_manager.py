"""WebSocket 连接管理器"""

import asyncio
import logging
from collections import deque
from typing import Dict, List
from fastapi import WebSocket

logger = logging.getLogger(__name__)

# 每个任务最多缓存的消息数
MAX_BUFFERED_MESSAGES = 200


class ConnectionManager:
    """管理 WebSocket 连接，支持消息缓冲与断点续连"""
    
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}
        # 每个任务的消息缓冲区，用于断线重连后回放
        self._message_buffers: Dict[str, deque] = {}
    
    # ========== 连接管理 ==========
    
    async def connect(self, task_id: str, websocket: WebSocket):
        """接受并注册连接"""
        await websocket.accept()
        self.active_connections[task_id] = websocket
        logger.info(f"WebSocket connected for task {task_id}")
    
    def disconnect(self, task_id: str):
        """移除连接（不取消任务）"""
        self.active_connections.pop(task_id, None)
        logger.info(f"WebSocket disconnected for task {task_id}")
    
    # ========== 消息发送 ==========
    
    async def send_message(self, task_id: str, message: dict):
        """发送消息到指定任务，并自动缓存可恢复的消息类型"""
        # 先缓存消息（不管连接是否存在）
        self._buffer_message(task_id, message)
        
        # 再尝试发送
        if task_id in self.active_connections:
            try:
                await self.active_connections[task_id].send_json(message)
            except Exception as e:
                logger.error(f"Failed to send WebSocket message for task {task_id}: {e}")
                self.disconnect(task_id)
    
    async def send_log(self, task_id: str, log_content: str):
        """发送 Agent 日志内容"""
        await self.send_message(task_id, {
            "type": "log",
            "task_id": task_id,
            "content": log_content
        })
    
    async def send_preview(self, task_id: str, pages: list):
        """发送 SVG 预览数据"""
        await self.send_message(task_id, {
            "type": "preview",
            "task_id": task_id,
            "pages": pages
        })
    
    async def send_svg_status(self, task_id: str, status: str, estimated_time: str = ""):
        """发送 SVG 生成状态更新"""
        msg = {
            "type": "svg_status",
            "task_id": task_id,
            "status": status,
        }
        if estimated_time:
            msg["estimated_time"] = estimated_time
        await self.send_message(task_id, msg)
    
    async def send_broadcast_status(self, task_id: str, status: str, **kwargs):
        """广播任务状态更新"""
        await self.send_message(task_id, {
            "type": "status",
            "task_id": task_id,
            "status": status,
            **kwargs
        })
    
    async def send_completed(self, task_id: str, file: str, file_url: str = "", message: str = "幻灯片生成完成"):
        """发送任务完成消息"""
        msg = {
            "type": "completed",
            "task_id": task_id,
            "file": file,
            "message": message,
        }
        if file_url:
            msg["file_url"] = file_url
        await self.send_message(task_id, msg)
    
    async def send_task_ended(self, task_id: str, reason: str, message: str = ""):
        """发送任务结束消息"""
        await self.send_message(task_id, {
            "type": "task_ended",
            "task_id": task_id,
            "reason": reason,
            "message": message,
        })
    
    async def broadcast(self, message: dict):
        """广播消息到所有连接"""
        async def send_to_connection(task_id: str, websocket: WebSocket):
            try:
                await websocket.send_json(message)
            except Exception as e:
                logger.warning(f"Failed to broadcast to task {task_id}: {e}")
        
        tasks = [
            send_to_connection(task_id, ws)
            for task_id, ws in self.active_connections.items()
        ]
        
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
    
    # ========== 消息缓冲区（断点续连） ==========
    
    def _buffer_message(self, task_id: str, message: dict):
        """缓存消息到缓冲区，只缓存可恢复的消息类型"""
        msg_type = message.get("type", "")
        
        # 只缓存这些类型的消息（含 queue 系列消息，支持排队 WS 断点恢复）
        if msg_type not in ("preview", "log", "status", "svg_status", "completed", "task_ended", "error", "queue_update", "queue_started", "queue_cancelled", "queue_connected"):
            return
        
        # 初始化缓冲区
        if task_id not in self._message_buffers:
            self._message_buffers[task_id] = deque(maxlen=MAX_BUFFERED_MESSAGES)
        
        self._message_buffers[task_id].append(message)
    
    def get_buffered_messages(self, task_id: str) -> List[dict]:
        """获取任务的所有缓冲消息"""
        return list(self._message_buffers.get(task_id, []))
    
    def clear_buffer(self, task_id: str):
        """清除任务的缓冲区"""
        self._message_buffers.pop(task_id, None)
    
    def has_buffer(self, task_id: str) -> bool:
        """检查任务是否有缓冲消息"""
        return task_id in self._message_buffers and len(self._message_buffers[task_id]) > 0
