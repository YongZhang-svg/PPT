"""文件上传处理服务"""

import logging
import os
from pathlib import Path
from typing import List
from fastapi import UploadFile, HTTPException

from ..core.config import settings

logger = logging.getLogger(__name__)

# 允许的文件扩展名
ALLOWED_EXTENSIONS = {'.txt', '.md', '.docx', '.pdf', '.doc', '.pptx', '.ppt'}

# 最大文件大小（10MB）
MAX_FILE_SIZE = 10 * 1024 * 1024


async def save_uploaded_files(task_id: str, files: List[UploadFile]) -> List[str]:
    """保存上传的文件，包含安全验证。
    
    Args:
        task_id: 任务 ID
        files: 上传的文件列表
        
    Returns:
        保存的文件路径列表
        
    Raises:
        HTTPException: 文件验证失败时抛出
    """
    if not files:
        return []
    
    logger.info(f"Uploading {len(files)} files for task {task_id}")
    
    # 创建任务上传目录
    task_upload_dir = settings.UPLOAD_DIR / task_id
    task_upload_dir.mkdir(parents=True, exist_ok=True)
    
    uploaded_paths = []
    
    for f in files:
        if not f.filename:
            continue
        
        # 【安全修复】防止路径遍历攻击：使用 os.path.basename 移除路径部分
        safe_filename = os.path.basename(f.filename)
        
        # 【安全修复】验证文件扩展名
        file_ext = os.path.splitext(safe_filename)[1].lower()
        if file_ext not in ALLOWED_EXTENSIONS:
            logger.warning(f"Rejected file with unsupported extension: {safe_filename}")
            raise HTTPException(
                status_code=400,
                detail=f"不支持的文件类型: {file_ext}。仅支持: {', '.join(ALLOWED_EXTENSIONS)}"
            )
        
        # 【安全修复】验证文件名不为空或危险名称
        if not safe_filename or safe_filename.startswith('.'):
            logger.warning(f"Rejected file with invalid name: {safe_filename}")
            raise HTTPException(
                status_code=400,
                detail="文件名无效"
            )
        
        save_path = task_upload_dir / safe_filename
        
        # 【安全修复】读取文件内容并验证大小
        content = await f.read()
        if len(content) > MAX_FILE_SIZE:
            logger.warning(f"Rejected oversized file: {safe_filename} ({len(content)} bytes)")
            raise HTTPException(
                status_code=400,
                detail=f"文件大小超过限制（最大{MAX_FILE_SIZE // 1024 // 1024}MB）"
            )
        
        # 写入文件
        with open(save_path, "wb") as buf:
            buf.write(content)
        
        uploaded_paths.append(str(save_path))
        logger.info(f"Saved file: {save_path} ({len(content)} bytes)")
    
    return uploaded_paths


def cleanup_upload_dir(task_id: str):
    """清理任务的上传目录。
    
    Args:
        task_id: 任务 ID
    """
    upload_dir = settings.UPLOAD_DIR / task_id
    if upload_dir.exists():
        try:
            import shutil
            shutil.rmtree(upload_dir)
            logger.info(f"Cleaned up upload directory: {upload_dir}")
        except Exception as e:
            logger.warning(f"Failed to cleanup upload directory {upload_dir}: {e}")