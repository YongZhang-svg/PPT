"""Application configuration

双节点模型路由架构：
  - 两个模型节点：GLM 和 DeepSeek
  - 每个节点有不同的并发限制
  - 排队信息存储在数据库中
  - 直接执行 oh -p 子进程，不使用 SandboxPool
"""

import os
from pathlib import Path


class Settings:
    """应用配置管理（双节点模型路由架构）"""

    # 基础配置
    PROJECTS_ROOT: Path = Path(os.getenv("PROJECTS_ROOT", "/app/projects"))
    UPLOAD_DIR: Path = Path("/app/uploads")
    LOG_DIR: Path = PROJECTS_ROOT / "logs"
    DATABASE_URL: str = os.getenv("DATABASE_URL", "postgresql://ppt:ppt123@localhost:5432/ppt_agent")  # PostgreSQL 连接串

    # 节点配置
    MACHINE_ID: str = os.getenv("MACHINE_ID", "node-local")
    
    # 并发限制配置（每个节点只需配置自己的并发数）
    MAX_CONCURRENT: int = int(os.getenv("MAX_CONCURRENT", "40"))
    
    # 单用户最大并发任务数（同一用户最多同时运行/排队的任务数）
    MAX_USER_CONCURRENT: int = int(os.getenv("MAX_USER_CONCURRENT", "3"))

    # API Key 配置（支持多模型）
    API_KEY_ENDPOINT: str = os.getenv("API_KEY_ENDPOINT", "")
    API_KEY_AUTH_TOKEN: str = os.getenv("API_KEY_AUTH_TOKEN", "")
    
    # 各个模型的 API Key
    GLM_API_KEY: str = os.getenv("GLM_API_KEY", "")
    DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
    
    # 默认模型
    DEFAULT_MODEL: str = os.getenv("DEFAULT_MODEL", "GLM-5.1")

    # MinIO 对象存储配置
    MINIO_ENDPOINT: str = os.getenv("MINIO_ENDPOINT", "")
    MINIO_ACCESS_KEY: str = os.getenv("MINIO_ACCESS_KEY", "")
    MINIO_SECRET_KEY: str = os.getenv("MINIO_SECRET_KEY", "")
    MINIO_BUCKET_NAME: str = os.getenv("MINIO_BUCKET_NAME", "ppt-files")
    MINIO_SECURE: bool = os.getenv("MINIO_SECURE", "false").lower() == "true"

    # PPTX 加密服务配置
    ENCRYPTION_API_URL: str = os.getenv("ENCRYPTION_API_URL", "http://12.244.130.39/ELLM.ELLM-OFFICE.V-1.0/pptEncryptFile.upload")
    ENCRYPTION_TIMEOUT: int = int(os.getenv("ENCRYPTION_TIMEOUT", "120"))
    ENCRYPTION_ENABLED: bool = os.getenv("ENCRYPTION_ENABLED", "true").lower() == "true"

    # 任务执行超时（2.5 小时），超过此时间自动标记为 failed
    TASK_TIMEOUT: int = int(os.getenv("TASK_TIMEOUT", "9000"))

    # ─── 预约任务配置 ────────────────────────────────────
    # 预约任务最大并发数
    RESERVATION_MAX_CONCURRENT: int = int(os.getenv("RESERVATION_MAX_CONCURRENT", "20"))
    # 预约调度器检查间隔（秒）
    RESERVATION_CHECK_INTERVAL: int = int(os.getenv("RESERVATION_CHECK_INTERVAL", "300"))

    def __init__(self):
        """初始化配置，确保目录存在"""
        self.PROJECTS_ROOT.mkdir(parents=True, exist_ok=True)
        self.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.LOG_DIR.mkdir(parents=True, exist_ok=True)
    
    def get_api_key(self, model: str) -> str:
        """根据模型获取对应的 API Key"""
        if "glm" in model.lower() or "5.1" in model:
            return self.GLM_API_KEY
        elif "deepseek" in model.lower() or "v4" in model.lower():
            return self.DEEPSEEK_API_KEY
        else:
            # 默认返回 GLM 的 API Key
            return self.GLM_API_KEY

    def get_max_concurrent(self, model: str = None) -> int:
        """根据模型和当前节点配置获取对应的并发限制
        
        当前节点只执行对应模型的任务，其他模型返回 0。
        """
        if model is None:
            return self.MAX_CONCURRENT
        
        
        machine_base = self.MACHINE_ID
        
        # 前缀匹配
        if machine_base.lower() == model.lower():
            return self.MAX_CONCURRENT
        
        # 模型不匹配，返回 0
        return 0


# 全局配置实例
settings = Settings()