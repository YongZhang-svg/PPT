"""MinIO 对象存储服务

上传生成的 PPT / SVG 文件到 MinIO。
对象命名规则：
  PPT:  {user_id}/projects/{project_name}/ppt/{filename}
  SVG:  {user_id}/projects/{project_name}/svg/{filename}
"""

import asyncio
import logging
import os
import re
from pathlib import Path
from typing import Optional, List
from ..core.config import settings

logger = logging.getLogger(__name__)


class MinIOService:
    """MinIO 对象存储服务"""

    def __init__(self):
        self._client = None
        self._initialized = False

    def _init_client(self) -> bool:
        """初始化 MinIO 客户端"""
        if self._initialized:
            return True

        if not all([settings.MINIO_ENDPOINT, settings.MINIO_ACCESS_KEY,
                     settings.MINIO_SECRET_KEY, settings.MINIO_BUCKET_NAME]):
            logger.warning("MinIO not fully configured, upload will be skipped")
            return False

        try:
            from minio import Minio

            self._client = Minio(
                settings.MINIO_ENDPOINT,
                access_key=settings.MINIO_ACCESS_KEY,
                secret_key=settings.MINIO_SECRET_KEY,
                secure=settings.MINIO_SECURE,
            )

            # 确保 bucket 存在
            bucket = settings.MINIO_BUCKET_NAME
            if not self._client.bucket_exists(bucket):
                self._client.make_bucket(bucket)
                logger.info(f"Created MinIO bucket: {bucket}")

            self._initialized = True
            logger.info(f"MinIO client initialized (endpoint={settings.MINIO_ENDPOINT})")
            return True

        except ImportError:
            logger.warning("minio package not installed, upload disabled")
            return False
        except Exception as e:
            logger.error(f"Failed to initialize MinIO client: {e}")
            return False

    # ─── 通用上传 ─────────────────────────────────────

    async def _upload(self, object_key: str, file_path: str) -> Optional[str]:
        """上传文件到指定 object_key

        Args:
            object_key: MinIO 对象路径
            file_path: 本地文件路径

        Returns:
            文件访问 URL 或 None
        """
        if not self._init_client():
            return None

        if not os.path.isfile(file_path):
            logger.error(f"File not found: {file_path}")
            return None

        try:
            loop = asyncio.get_event_loop()
            url = await loop.run_in_executor(
                None,
                self._do_upload,
                object_key,
                file_path,
            )
            return url
        except Exception as e:
            logger.error(f"MinIO upload failed for {file_path}: {e}")
            return None

    def _do_upload(self, object_key: str, file_path: str) -> Optional[str]:
        """执行实际上传"""
        try:
            self._client.fput_object(
                settings.MINIO_BUCKET_NAME,
                object_key,
                file_path,
            )

            # 构建访问 URL
            file_url = self._build_url(object_key)

            logger.info(f"Uploaded to MinIO: {file_url}")
            return file_url

        except Exception as e:
            logger.error(f"MinIO upload error: {e}")
            return None

    def _build_url(self, object_key: str) -> str:
        """返回后端代理路径，前端通过 /ppt_agent/api/minio/ 由后端代理下载"""
        bucket = settings.MINIO_BUCKET_NAME
        return f"/ppt_agent/api/minio/{bucket}/{object_key}"

    # ─── 文件流读取（后端代理下载用） ─────────────────────

    async def get_object_stream(self, bucket: str, object_key: str):
        """从 MinIO 获取文件流

        Returns:
            文件流对象（需在读取后关闭），或 None
        """
        if not self._init_client():
            return None

        try:
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                self._do_get_object,
                bucket,
                object_key,
            )
            return response
        except Exception as e:
            logger.error(f"MinIO get_object failed for {object_key}: {e}")
            return None

    def _do_get_object(self, bucket: str, object_key: str):
        """执行实际文件读取"""
        try:
            response = self._client.get_object(bucket, object_key)
            return response
        except Exception as e:
            logger.error(f"MinIO get_object error: {e}")
            return None

    # ─── PPT 上传 ─────────────────────────────────────

    async def upload_ppt(self, user_id: str, project_name: str, file_path: str) -> Optional[str]:
        """上传 PPT 文件到 MinIO（结构化路径）

        Path: {user_id}/projects/{project_name}/ppt/{filename}
        """
        filename = os.path.basename(file_path)
        object_key = f"{user_id}/projects/{project_name}/ppt/{filename}"
        return await self._upload(object_key, file_path)

    # ─── SVG 批量上传 ─────────────────────────────────

    async def upload_svg_files(self, user_id: str, project_name: str,
                                svg_dir: Path) -> List[dict]:
        """上传目录下所有 SVG 文件到 MinIO，返回 URL 列表

        Path: {user_id}/projects/{project_name}/svg/{filename}

        Returns:
            [{page: int, filename: str, url: str}, ...]
        """
        if not svg_dir.is_dir():
            logger.warning(f"SVG directory not found: {svg_dir}")
            return []

        results = []
        for f in sorted(svg_dir.glob("*.svg")):
            # 从文件名提取页码（如 "1.svg" → 1, "slide_3.svg" → 3）
            match = re.match(r'^(\d+)', f.stem)
            page = int(match.group(1)) if match else 0

            object_key = f"{user_id}/projects/{project_name}/svg/{f.name}"
            url = await self._upload(object_key, str(f))
            if url:
                results.append({"page": page, "filename": f.name, "url": url})

        logger.info(f"Uploaded {len(results)} SVGs for project {project_name}")
        return results

    # ─── 兼容旧接口（逐步废弃） ────────────────────────

    async def upload_file(self, user_id: str, task_id: str, file_path: str) -> Optional[str]:
        """上传文件到 MinIO（旧接口，对象名不含 project_name）

        保留以兼容现有调用方，新代码请使用 upload_ppt / upload_svg_files。
        """
        filename = os.path.basename(file_path)
        object_key = f"{user_id}/{task_id}/{filename}"
        return await self._upload(object_key, file_path)

    # ─── 删除 ─────────────────────────────────────────

    # ─── 模板 zip 上传/下载/解压 ──────────────────────

    async def upload_template_zip(self, login_name: str, template_id: str,
                                    local_zip_path: str) -> Optional[str]:
        """上传用户模板 zip 到 MinIO

        Path: users/{login_name}/templates/{template_id}/template.zip

        Returns:
            代理 URL 或 None
        """
        object_key = f"users/{login_name}/templates/{template_id}/template.zip"
        return await self._upload(object_key, local_zip_path)

    async def download_template_zip(self, object_key: str, dest_dir: str) -> Optional[str]:
        """从 MinIO 下载模板 zip 到本地目录

        Args:
            object_key: MinIO 对象路径
            dest_dir: 下载到的目标目录

        Returns:
            本地 zip 文件路径，或 None
        """
        import os
        if not self._init_client():
            return None

        os.makedirs(dest_dir, exist_ok=True)
        local_path = os.path.join(dest_dir, "template.zip")

        try:
            loop = asyncio.get_event_loop()

            def _do_download():
                response = self._client.get_object(
                    settings.MINIO_BUCKET_NAME, object_key
                )
                with open(local_path, "wb") as f:
                    for chunk in response.stream(32 * 1024):
                        f.write(chunk)
                response.close()
                response.release_conn()
                return local_path

            result = await loop.run_in_executor(None, _do_download)
            logger.info(f"Downloaded template zip to {local_path}")
            return result
        except Exception as e:
            logger.error(f"Failed to download template zip {object_key}: {e}")
            return None

    @staticmethod
    def extract_template_zip(zip_path: str, extract_dir: str) -> bool:
        """解压模板 zip 到目标目录

        Args:
            zip_path: zip 文件路径
            extract_dir: 解压目标目录

        Returns:
            是否成功
        """
        import zipfile
        try:
            os.makedirs(extract_dir, exist_ok=True)
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)
            logger.info(f"Extracted template zip to {extract_dir}")
            return True
        except Exception as e:
            logger.error(f"Failed to extract template zip {zip_path}: {e}")
            return False

    async def delete_file(self, object_key: str) -> bool:
        """从 MinIO 删除文件"""
        if not self._init_client():
            return False

        try:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                None,
                self._do_delete,
                object_key,
            )
            return True
        except Exception as e:
            logger.error(f"MinIO delete failed for {object_key}: {e}")
            return False

    def _do_delete(self, object_key: str) -> None:
        """执行实际删除"""
        self._client.remove_object(settings.MINIO_BUCKET_NAME, object_key)

    async def delete_project_files(self, user_id: str, project_name: str) -> bool:
        """删除项目中所有文件（PPT + SVG）

        Path prefix: {user_id}/projects/{project_name}/
        """
        if not self._init_client():
            return False

        try:
            prefix = f"{user_id}/projects/{project_name}/"
            loop = asyncio.get_event_loop()

            # 列出所有对象
            objects = await loop.run_in_executor(
                None,
                lambda: list(self._client.list_objects(
                    settings.MINIO_BUCKET_NAME, prefix=prefix, recursive=True
                ))
            )

            if not objects:
                logger.info(f"No MinIO objects found for prefix {prefix}")
                return True

            # 批量删除
            object_names = [o.object_name for o in objects]
            errors = await loop.run_in_executor(
                None,
                lambda: self._client.remove_objects(
                    settings.MINIO_BUCKET_NAME, object_names
                ),
            )
            # remove_objects returns errors iterator
            has_error = False
            for err in errors:
                logger.warning(f"MinIO delete error for {err}: {errors[err]}")
                has_error = True

            if not has_error:
                logger.info(f"Deleted {len(object_names)} MinIO objects for {prefix}")
            return not has_error

        except Exception as e:
            logger.error(f"MinIO delete_project_files failed for {user_id}/{project_name}: {e}")
            return False

    async def clean_old_files(self, days: int = 30) -> int:
        """清理 N 天前的所有文件

        Returns:
            删除的文件数
        """
        if not self._init_client():
            return 0

        try:
            import datetime
            loop = asyncio.get_event_loop()
            cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)

            # 列出所有对象
            objects = await loop.run_in_executor(
                None,
                lambda: list(self._client.list_objects(
                    settings.MINIO_BUCKET_NAME, recursive=True
                ))
            )

            old = [o for o in objects if o.last_modified < cutoff]
            if not old:
                logger.info(f"No MinIO objects older than {days} days found")
                return 0

            object_names = [o.object_name for o in old]
            errors = await loop.run_in_executor(
                None,
                lambda: self._client.remove_objects(
                    settings.MINIO_BUCKET_NAME, object_names
                ),
            )
            has_error = False
            for err in errors:
                logger.warning(f"MinIO clean_old_files error: {err}")
                has_error = True

            if not has_error:
                logger.info(f"Cleaned {len(old)} MinIO objects older than {days} days")
            return len(old) if not has_error else 0

        except Exception as e:
            logger.error(f"MinIO clean_old_files failed: {e}")
            return 0


# 全局单例
minio_service = MinIOService()
