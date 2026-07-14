"""定时清理服务

每天凌晨 2:00 执行：
- 删除 .openharness/data/memory/ 和 .openharness/data/sessions/ 下的所有子文件夹
- 清理过期的项目文件、上传文件、日志
"""

import logging
import time
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from threading import Thread

from ..core.config import settings

logger = logging.getLogger(__name__)

# 需要清理的目录列表（删除所有子文件夹）
CLEAN_DIRS = [
    "/root/.openharness/data/memory/",
    "/root/.openharness/data/sessions/",
    "/root/.openharness/local_rules/",
    "/app/.openharness/data/memory/",
    "/app/.openharness/data/sessions/",
    "/app/.openharness/local_rules/",
]


class CleanupService:
    """定时清理服务（每天凌晨 2:00 执行）"""

    def __init__(self, max_age: int = 86400):
        self.max_age = max_age
        self._running = False

    def start(self):
        if self._running:
            logger.warning("Cleanup service already running")
            return
        self._running = True
        thread = Thread(target=self._cleanup_loop, daemon=True)
        thread.start()
        logger.info("Cleanup service started (scheduled at 02:00 daily)")

    def stop(self):
        self._running = False
        logger.info("Cleanup service stopped")

    def _seconds_until_2am(self) -> float:
        """计算到下一次凌晨 2:00 的秒数"""
        now = datetime.now()
        target = now.replace(hour=2, minute=0, second=0, microsecond=0)
        if now >= target:
            target += timedelta(days=1)
        return (target - now).total_seconds()

    def _cleanup_loop(self):
        # 启动时立即执行一次
        logger.info("Running initial cleanup on startup")
        self._run_cleanup()

        while self._running:
            try:
                # 等待到凌晨 2:00
                seconds = self._seconds_until_2am()
                logger.info(f"Next cleanup at 02:00 (in {seconds / 3600:.1f} hours)")
                time.sleep(seconds)

                if not self._running:
                    break

                self._run_cleanup()
            except Exception as e:
                logger.error(f"Error in cleanup loop: {e}")

    def _run_cleanup(self):
        """执行一次完整清理"""
        logger.info("Starting cleanup")
        self._cleanup_sessions()
        self._cleanup_old_files()
        logger.info("Cleanup completed")

    def _cleanup_sessions(self):
        """删除 memory / sessions / local_rules 下的所有文件和子文件夹"""
        for dir_path in CLEAN_DIRS:
            path = Path(dir_path)
            if not path.is_dir():
                logger.debug(f"Clean directory not found: {dir_path}")
                continue
            try:
                for entry in path.iterdir():
                    if entry.is_dir():
                        shutil.rmtree(entry, ignore_errors=True)
                        logger.info(f"Deleted directory: {entry}")
                    else:
                        entry.unlink(missing_ok=True)
                        logger.info(f"Deleted file: {entry}")
            except Exception as e:
                logger.warning(f"Failed to clean directory {dir_path}: {e}")

    def _cleanup_old_files(self):
        """清理过期的项目文件、上传文件、日志"""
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

    def _is_old(self, path: Path, max_age: int) -> bool:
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
