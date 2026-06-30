"""模板管理 API 路由

提供模板列表获取、模板权限管理、个人模板上传/删除接口。
"""

import logging
import os
import uuid
from fastapi import APIRouter, HTTPException, Query, UploadFile, File, Form
from pydantic import BaseModel
from typing import Optional

from ..services.template_store import template_store
from ..services.minio import minio_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/templates", tags=["templates"])


class GrantPermissionRequest(BaseModel):
    """授予模板权限请求"""
    login_name: str
    template_key: str


class RevokePermissionRequest(BaseModel):
    """撤销模板权限请求"""
    login_name: str
    template_key: str


class CreateTemplateRequest(BaseModel):
    """创建公共模板请求（管理员用）"""
    id: str
    name: str
    tag: str = ""
    public: bool = True
    file_url: str = ""


class UpdateTemplateRequest(BaseModel):
    """更新公共模板请求（管理员用）"""
    name: Optional[str] = None
    tag: Optional[str] = None
    public: Optional[bool] = None
    file_url: Optional[str] = None
    granted_users: Optional[list[str]] = None


# ─── 接口 ──────────────────────────────────────────


@router.get("")
async def get_templates(login_name: str = Query("", description="用户标识")):
    """获取平台模板列表

    login_name 为空时返回所有模板，有值时只返回该用户可访问的平台模板
    （公共模板 + 被授权的党建模板，不含个人模板）。
    """
    if login_name:
        db_templates = template_store.get_accessible_templates(login_name)
    else:
        db_templates = template_store.get_all_templates()

    templates = []
    for t in db_templates:
        templates.append({
            "key": t["id"],
            "name": t["name"],
            "tag": t["tag"],
            "public": t["public"],
        })

    return {"templates": templates}


@router.post("")
async def create_template(req: CreateTemplateRequest):
    """管理员创建新模板"""
    if template_store.get_template(req.id):
        raise HTTPException(400, f"模板 '{req.id}' 已存在")

    record = template_store.create_template(
        template_id=req.id,
        name=req.name,
        tag=req.tag,
        public=req.public,
        file_url=req.file_url,
    )
    if not record:
        raise HTTPException(500, "模板创建失败")

    logger.info(f"Admin created template '{req.id}' (name={req.name})")
    return {"success": True, "template": record}


@router.put("/{template_id}")
async def update_template(template_id: str, req: UpdateTemplateRequest):
    """管理员更新模板信息（如设为公共）"""
    existing = template_store.get_template(template_id)
    if not existing:
        raise HTTPException(404, f"模板 '{template_id}' 不存在")

    kwargs = {k: v for k, v in req.dict(exclude_none=True).items()}
    if not kwargs:
        return {"success": True, "message": "无需更新"}

    ok = template_store.update_template(template_id, **kwargs)
    if not ok:
        raise HTTPException(500, "模板更新失败")

    logger.info(f"Admin updated template '{template_id}': {kwargs}")
    return {"success": True, "message": f"模板 '{template_id}' 已更新"}


@router.get("/my")
async def get_my_templates(login_name: str = Query(..., description="用户标识")):
    """获取当前用户的个人模板"""
    if not login_name:
        raise HTTPException(400, "login_name 不能为空")
    my_templates = template_store.get_personal_templates(login_name)
    return {"templates": my_templates}


@router.post("/upload")
async def upload_template(
    file: UploadFile = File(..., description="模板 zip 文件"),
    name: str = Form(..., description="模板名称"),
    login_name: str = Form(..., description="上传用户"),
):
    """上传个人模板（zip 格式）到 MinIO"""
    if not file.filename or not file.filename.endswith(".zip"):
        raise HTTPException(400, "仅支持 zip 格式的模板文件")
    if not login_name:
        raise HTTPException(400, "login_name 不能为空")

    template_id = uuid.uuid4().hex[:12]

    from ..core.config import settings
    temp_dir = settings.UPLOAD_DIR / "temp_uploads" / template_id
    os.makedirs(str(temp_dir), exist_ok=True)
    temp_path = str(temp_dir / "template.zip")

    try:
        content = await file.read()
        with open(temp_path, "wb") as f:
            f.write(content)
    except Exception as e:
        logger.error(f"Failed to save uploaded file: {e}")
        raise HTTPException(500, "文件保存失败")

    file_url = await minio_service.upload_template_zip(login_name, template_id, temp_path)
    if not file_url:
        try:
            os.remove(temp_path)
            os.rmdir(str(temp_dir))
        except Exception:
            pass
        raise HTTPException(500, "MinIO 上传失败")

    record = template_store.create_user_template(template_id, name, login_name, file_url)

    try:
        os.remove(temp_path)
        os.rmdir(str(temp_dir))
    except Exception:
        pass

    if not record:
        raise HTTPException(500, "数据库记录创建失败")

    logger.info(f"User '{login_name}' uploaded template '{name}' (id={template_id})")
    return {"success": True, "template": record}


@router.delete("/{template_id}")
async def delete_my_template(
    template_id: str,
    login_name: str = Query(..., description="用户标识"),
):
    """删除个人模板（仅所有者可删）"""
    if not login_name:
        raise HTTPException(400, "login_name 不能为空")

    template = template_store.get_user_template(template_id)
    if not template:
        raise HTTPException(404, "模板不存在")
    if template.get("login_name") != login_name:
        raise HTTPException(403, "只能删除自己的模板")

    object_key = f"users/{login_name}/templates/{template_id}/template.zip"
    try:
        await minio_service.delete_file(object_key)
    except Exception as e:
        logger.warning(f"Failed to delete MinIO template file: {e}")

    ok = template_store.delete_user_template(template_id, login_name)
    if not ok:
        raise HTTPException(500, "删除失败")

    logger.info(f"User '{login_name}' deleted template id={template_id}")
    return {"success": True, "message": "模板已删除"}


@router.get("/permissions/{login_name}")
async def get_user_permissions(login_name: str):
    """获取指定用户的模板权限列表"""
    keys = template_store.get_user_template_keys(login_name)
    permissions = []
    for k in keys:
        # 从 DB 查询模板信息
        info = template_store.get_template(k)
        permissions.append({
            "template_key": k,
            "name": info["name"] if info else k,
        })
    return {"login_name": login_name, "permissions": permissions}


@router.post("/permissions")
async def grant_permission(req: GrantPermissionRequest):
    """授予用户模板访问权限"""
    # 从 DB 校验模板存在
    info = template_store.get_template(req.template_key)
    if not info:
        raise HTTPException(400, f"模板 '{req.template_key}' 不存在")

    ok = template_store.grant_template_permission(req.login_name, req.template_key)
    if ok:
        logger.info(f"Granted template '{req.template_key}' to user '{req.login_name}'")
        return {"success": True, "message": f"已为用户 {req.login_name} 授予模板 {req.template_key}"}
    return {"success": False, "message": "权限已存在或操作失败"}


@router.delete("/permissions")
async def revoke_permission(req: RevokePermissionRequest):
    """撤销用户模板访问权限"""
    # 从 DB 校验模板存在
    info = template_store.get_template(req.template_key)
    if not info:
        raise HTTPException(400, f"模板 '{req.template_key}' 不存在")

    ok = template_store.revoke_template_permission(req.login_name, req.template_key)
    if ok:
        logger.info(f"Revoked template '{req.template_key}' from user '{req.login_name}'")
        return {"success": True, "message": f"已撤销用户 {req.login_name} 的模板 {req.template_key} 权限"}
    return {"success": False, "message": "权限不存在或操作失败"}
