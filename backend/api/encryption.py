import logging
import mimetypes
import urllib.parse

import httpx
from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from fastapi.responses import Response

from ..core.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/encryption", tags=["encryption"])


@router.post("/encrypt")
async def encrypt_file(
    file: UploadFile = File(..., description="待加密的PPTX文件"),
    guwp_token: str = Form(..., description="加密服务认证token"),
):
    if not settings.ENCRYPTION_ENABLED:
        raise HTTPException(400, "加密功能未启用")

    try:
        file_bytes = await file.read()
        filename = file.filename or "presentation.pptx"
        stem = filename.rsplit(".", 1)[0] if "." in filename else filename

        mime_type = (
            mimetypes.guess_type(filename)[0]
            or "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        )

        async with httpx.AsyncClient(
            timeout=settings.ENCRYPTION_TIMEOUT, trust_env=False, proxy=None
        ) as client:
            files = {"file": (f"{stem}.pptx", file_bytes, mime_type)}
            headers = {"Accept": "*/*", "guwp-token": guwp_token}
            response = await client.post(
                settings.ENCRYPTION_API_URL, files=files, headers=headers
            )

        if response.status_code == 200:
            content_type = response.headers.get("Content-Type", "")
            if "application/json" in content_type:
                try:
                    json_body = response.json()
                    rsp_head = json_body.get("RSP_HEAD", {})
                    error_code = rsp_head.get("ERROR_CODE", "")
                    if error_code == "ELLM0000030003":
                        logger.warning(f"加密服务认证失败，token可能已过期: {rsp_head.get('ERROR_MESSAGE', '')}")
                        raise HTTPException(401, "请刷新后重试")
                except HTTPException:
                    raise
                except Exception:
                    pass
                logger.error(f"加密服务返回错误: {response.text[:500]}")
                raise HTTPException(502, f"加密服务返回错误: {response.text[:200]}")
            try:
                json_body = response.json()
                rsp_head = json_body.get("RSP_HEAD", {})
                error_code = rsp_head.get("ERROR_CODE", "")
                if error_code == "ELLM0000030003":
                    logger.warning(f"加密服务认证失败，token可能已过期: {rsp_head.get('ERROR_MESSAGE', '')}")
                    raise HTTPException(401, "请刷新后重试")
            except HTTPException:
                raise
            except Exception:
                pass
            disposition = response.headers.get("Content-Disposition", "")
            encrypted_filename = filename
            if "filename=" in disposition:
                raw_encrypted = disposition.split("filename=")[-1].strip('"')
                edlp_stem = raw_encrypted.rsplit(".edlp", 1)[0] if raw_encrypted.endswith(".edlp") else raw_encrypted
                encrypted_filename = f"{edlp_stem}.pptx.edlp"

            logger.info(
                f"加密成功，文件大小: {len(response.content)} 字节，文件名: {encrypted_filename}"
            )
        else:
            logger.error(
                f"加密服务请求失败: status={response.status_code}, response={response.text[:500]}"
            )
            raise HTTPException(502, f"加密服务请求失败 ({response.status_code})")

        encoded_filename = urllib.parse.quote(encrypted_filename.encode("utf-8"))
        return Response(
            content=response.content,
            media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}"
            },
        )
    except httpx.TimeoutException:
        logger.error("Encryption API timeout")
        raise HTTPException(504, "文件加密服务超时，请稍后重试")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Encryption failed: {e}")
        raise HTTPException(500, "文件加密失败，请稍后重试")
