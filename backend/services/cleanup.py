"""定时清理服务"""

import logging
import time
import shutil
from pathlib import Path
from threading import Thread

from ..core.config import settings

logger = logging.getLogger(__name__)

# 需要清理的会话目录列表
SESSION_DIRS = [
    "/root/.openharness/data/sessions/app-0c35eebf403c/",
    "/app/.openharness/data/sessions/app-0c35eebf403c/",
]


class CleanupService:
    """定时清理服务"""
    
    def __init__(self, cleanup_interval: int = 3600, max_age: int = 86400):
        """初始化清理服务
        
        Args:
            cleanup_interval: 清理间隔（秒），默认 1 小时
            max_age: 文件最大保留时间（秒），默认 24 小时
        """
        self.cleanup_interval = cleanup_interval
        self.max_age = max_age
        self._running = False
    
    def start(self):
        """启动清理服务（后台线程）"""
        if self._running:
            logger.warning("Cleanup service already running")
            return
        
        self._running = True
        thread = Thread(target=self._cleanup_loop, daemon=True)
        thread.start()
        logger.info(f"Cleanup service started (interval={self.cleanup_interval}s, max_age={self.max_age}s)")
    
    def stop(self):
        """停止清理服务"""
        self._running = False
        logger.info("Cleanup service stopped")
    
    def _cleanup_loop(self):
        """清理循环"""
        while self._running:
            try:
                self._cleanup_old_files()
            except Exception as e:
                logger.error(f"Error in cleanup loop: {e}")
            
            # 等待下次清理
            time.sleep(self.cleanup_interval)
    
    def _cleanup_old_files(self):
        """清理过期文件"""
        current_time = time.time()
        
        # 1. 清理过期的项目文件
        if settings.PROJECTS_ROOT.is_dir():
            for item in settings.PROJECTS_ROOT.iterdir():
                if item.is_dir() and self._is_old(item, self.max_age):
                    try:
                        shutil.rmtree(item)
                        logger.info(f"Cleaned up old project: {item}")
                    except Exception as e:
                        logger.warning(f"Failed to cleanup {item}: {e}")
        
        # 2. 清理过期的上传文件
        if settings.UPLOAD_DIR.is_dir():
            for item in settings.UPLOAD_DIR.iterdir():
                if item.is_dir() and self._is_old(item, self.max_age):
                    try:
                        shutil.rmtree(item)
                        logger.info(f"Cleaned up old uploads: {item}")
                    except Exception as e:
                        logger.warning(f"Failed to cleanup {item}: {e}")
        
        # 3. 清理过期的日志
        if settings.LOG_DIR.is_dir():
            for item in settings.LOG_DIR.iterdir():
                if item.is_file() and self._is_old(item, self.max_age):
                    try:
                        item.unlink()
                        logger.info(f"Cleaned up old log: {item}")
                    except Exception as e:
                        logger.warning(f"Failed to cleanup {item}: {e}")
        
        # 4. 清理过期的会话目录
        for session_dir in SESSION_DIRS:
            session_path = Path(session_dir)
            if session_path.is_dir():
                try:
                    for session_entry in session_path.iterdir():
                        if self._is_old(session_entry, self.max_age):
                            if session_entry.is_dir():
                                shutil.rmtree(session_entry)
                                logger.info(f"Cleaned up old session directory: {session_entry}")
                            else:
                                session_entry.unlink()
                                logger.info(f"Cleaned up old session file: {session_entry}")
                except Exception as e:
                    logger.warning(f"Failed to cleanup session directory {session_dir}: {e}")
            else:
                logger.debug(f"Session directory not found: {session_dir}")
    
    def _is_old(self, path: Path, max_age: int) -> bool:
        """检查文件是否过期"""
        try:
            mtime = path.stat().st_mtime
            return (time.time() - mtime) > max_age
        except Exception:
            return False


# 全局清理服务实例
cleanup_service = CleanupService()


def start_cleanup_scheduler():
    """启动清理调度器"""
    cleanup_service.start()