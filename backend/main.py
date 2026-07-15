"""FastAPI 应用 - PPT 生成服务

双节点模型路由架构：GLM-5.1 / DeepSeek-V4-Flash
每节点内嵌 Worker，直接执行 oh -p 子进程。
PostgreSQL 共享队列，SELECT FOR UPDATE SKIP LOCKED 竞争安全。
"""

import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .core.config import settings
from .core.websocket_manager import ConnectionManager
from .services.task_store import TaskStore
from .services.queue import QueueService
from .worker import Worker

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ─── 全局组件 ─────────────────────────────────────────────
ws_manager = ConnectionManager()
task_store = TaskStore()
queue_service = QueueService()
worker = Worker(
    task_store=task_store,
    queue_service=queue_service,
    ws_manager=ws_manager,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    logger.info(f"Starting PPT Generation Node (MACHINE_ID={settings.MACHINE_ID})")
    logger.info(f"PROJECTS_ROOT: {settings.PROJECTS_ROOT}")
    logger.info(f"MAX_CONCURRENT: {settings.MAX_CONCURRENT}")

    # 启动定时清理任务
    from .services.cleanup import start_cleanup_scheduler
    start_cleanup_scheduler()

    # 启动后台组件（包含僵尸进程收割器）
    await worker.start()

    # 启动任务超时检测器
    await worker.start_timeout_checker()

    # 启动预约调度器
    from .services.reservation_scheduler import ReservationScheduler
    reservation_scheduler = ReservationScheduler(
        task_store=task_store,
        ws_manager=ws_manager,
    )
    await reservation_scheduler.start(interval=settings.RESERVATION_CHECK_INTERVAL)

    # 启动 MinIO 定期清理（每天清理 30 天前的文件）
    await worker.start_minio_cleanup()

    yield  # 应用运行中

    # 关闭时清理
    await worker.stop_timeout_checker()
    await worker.shutdown()

    from .services.cleanup import cleanup_service
    cleanup_service.stop()


app = FastAPI(
    title="PPT Generation Service",
    version="2.0.0",
    description="双节点模型路由 + PostgreSQL 共享队列",
    lifespan=lifespan,
)

# CORS 配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

# 注册路由
from .api.tasks import router as tasks_router
from .api.websocket import router as websocket_router
from .api.minio_proxy import router as minio_router
from .api.templates import router as templates_router
from .api.reservations import router as reservations_router
from .api.encryption import router as encryption_router
app.include_router(tasks_router)
app.include_router(websocket_router)
app.include_router(minio_router)
app.include_router(templates_router)
app.include_router(reservations_router)
app.include_router(encryption_router)


@app.get("/health")
async def health():
    """健康检查"""
    queue_status = queue_service.get_status()
    return {
        "status": "ok",
        "machine_id": settings.MACHINE_ID,
        "active_tasks": len(worker.active_tasks),
        "max_concurrent": queue_service.max_concurrent,
        "available_slots": queue_status["available_slots"],
        "pending_in_queue": queue_status["pending_count"],
    }


@app.get("/")
async def root():
    """根路径"""
    return {
        "service": "PPT Generation Service",
        "version": "2.0.0",
        "machine_id": settings.MACHINE_ID,
        "max_concurrent": settings.MAX_CONCURRENT,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        ws_ping_interval=240,   # 240秒发送一次 ping
        ws_ping_timeout=240,    # 240秒等待 pong 响应
    )
