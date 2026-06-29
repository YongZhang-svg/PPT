"""MinIO 代理下载

前端不直接访问 MinIO，而是通过此后端接口代理下载。
这样无需 nginx 反代 MinIO，也不暴露 MinIO 地址/凭据。
"""

import logging
import mimetypes
from urllib.parse import quote
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from ..services.minio import minio_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

# 文件后缀 → MIME 类型映射
MIME_MAP = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".pdf": "application/pdf",
}


@router.get("/minio/{bucket}/{object_key:path}")
async def proxy_download(bucket: str, object_key: str):
    """从 MinIO 代理下载文件"""
    stream = await minio_service.get_object_stream(bucket, object_key)
    if stream is None:
        raise HTTPException(status_code=404, detail="File not found")

    # 从 object_key 提取文件名
    filename = object_key.rsplit("/", 1)[-1] if "/" in object_key else object_key
    
    # 根据后缀判断 MIME 类型和 Content-Disposition
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    media_type = MIME_MAP.get(ext, "application/octet-stream")
    
    # 图片/SVG 用 inline 让浏览器直接渲染，其他用 attachment 下载
    is_inline = ext in (".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp")
    encoded_filename = quote(filename, safe='')
    
    if is_inline:
        content_disposition = f"inline; filename=\"{encoded_filename}\"; filename*=UTF-8''{encoded_filename}"
    else:
        content_disposition = f"attachment; filename=\"{encoded_filename}\"; filename*=UTF-8''{encoded_filename}"

    return StreamingResponse(
        stream,
        media_type=media_type,
        headers={
            "Content-Disposition": content_disposition,
            "Access-Control-Allow-Origin": "*",
        },
    )
