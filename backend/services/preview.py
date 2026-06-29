"""SVG 预览处理服务

直接推送SVG文本，不转PNG。SVG是矢量文本，体积远小于PNG base64，
避免前端内存激增。
"""

import base64
import logging
import os
import re
from pathlib import Path
from typing import Optional, Dict

from ..core.config import settings

logger = logging.getLogger(__name__)


class PreviewService:
    """SVG 预览处理服务"""

    def __init__(self):
        # 预览缓存：{task_id: {page_num: {"content": svg_text, "mtime": mtime}}}
        self._preview_cache: Dict[str, Dict[int, Dict]] = {}

    def get_pages(self, task_id: str, project_path: Optional[str] = None) -> list:
        """从 svg_output/ 返回排序后的页面列表 [{page, filename, content}]。

        直接返回SVG文本（内嵌Base64图标），不转PNG，减少推送体积和前端内存占用。

        Args:
            task_id: 任务 ID
            project_path: 项目目录路径（可选，如果为 None 则自动查找）

        Returns:
            页面列表
        """
        # 查找项目目录
        if not project_path:
            project_path = self._find_project_dir(task_id)

        if not project_path:
            return []

        # 查找 SVG 目录
        svg_dir = Path(project_path) / "svg_output"
        if not svg_dir.is_dir():
            svg_dir = Path(project_path) / "svg_final"
        if not svg_dir.is_dir():
            return []

        # 初始化任务缓存
        if task_id not in self._preview_cache:
            self._preview_cache[task_id] = {}

        pages = []
        # 按文件修改时间（mtime）排序，确保页码顺序与文件生成顺序一致
        svg_files = sorted(svg_dir.glob("*.svg"), key=lambda f: f.stat().st_mtime)
        
        for idx, f in enumerate(svg_files):
            num = idx+1  # 按文件生成顺序分配页码（0, 1, 2, ...）

            # 检查文件修改时间
            current_mtime = f.stat().st_mtime
            cached = self._preview_cache[task_id].get(num)

            # 如果缓存命中且文件未修改，直接使用缓存
            if cached and cached.get("mtime") == current_mtime:
                pages.append({"page": num, "filename": f.name, "content": cached["content"]})
                continue

            # 缓存未命中或文件已修改，重新处理
            try:
                with open(f, 'r', encoding='utf-8') as svg_file:
                    svg_content = svg_file.read()
            except Exception as e:
                logger.warning(f"Failed to read SVG file {f}: {e}")
                continue

            # 在内存中嵌入Base64图标，不修改原始文件
            svg_content = self._embed_local_images(svg_content, f.parent)

            # 更新缓存（直接缓存SVG文本）
            self._preview_cache[task_id][num] = {
                "content": svg_content,
                "mtime": current_mtime
            }

            pages.append({"page": num, "filename": f.name, "content": svg_content})

        pages.sort(key=lambda p: p["page"])
        return pages

    def get_svg_path(self, task_id: str, page: int, project_path: Optional[str] = None) -> Optional[Path]:
        """返回特定页面 SVG 文件的完整路径。"""
        if not project_path:
            project_path = self._find_project_dir(task_id)

        if not project_path:
            return None

        for subdir in ("svg_output", "svg_final"):
            svg_dir = Path(project_path) / subdir
            if not svg_dir.is_dir():
                continue
            for f in svg_dir.glob("*.svg"):
                try:
                    match = re.match(r'^(\d+)', f.stem)
                    num = int(match.group(1)) if match else 0
                except (ValueError, AttributeError):
                    num = 0
                if num == page:
                    return f
        return None

    def clear_cache(self, task_id: str):
        """清理任务的预览缓存"""
        self._preview_cache.pop(task_id, None)

    def _find_project_dir(self, task_id: str) -> Optional[str]:
        """查找包含 uuid-{task_id} 的项目目录（支持嵌套查找）
        
        查找策略：
        1. 首先在 PROJECTS_ROOT 的一级子目录中查找
        2. 如果没找到，继续在二级子目录中查找（处理 /app/projects/projects/xxx 的情况）
        """
        if not settings.PROJECTS_ROOT.is_dir():
            return None

        # 策略1：直接在一级子目录中查找
        for d in settings.PROJECTS_ROOT.iterdir():
            if d.is_dir() and f"{task_id}" in d.name:
                return str(d)
        
        # 策略2：在二级子目录中查找（处理嵌套的 projects 目录）
        for d in settings.PROJECTS_ROOT.iterdir():
            if d.is_dir():
                for sub_d in d.iterdir():
                    if sub_d.is_dir() and f"{task_id}" in sub_d.name:
                        return str(sub_d)

        return None

    def _get_mime_type(self, filename: str, file_bytes: Optional[bytes] = None) -> str:
        """根据文件字节或扩展名返回MIME类型。"""
        if file_bytes:
            if file_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                return 'image/png'
            if file_bytes.startswith(b"\xff\xd8\xff"):
                return 'image/jpeg'
            if file_bytes.startswith((b"GIF87a", b"GIF89a")):
                return 'image/gif'
            if file_bytes.startswith(b"RIFF") and file_bytes[8:12] == b"WEBP":
                return 'image/webp'
            if file_bytes.lstrip().startswith(b"<svg"):
                return 'image/svg+xml'

        ext = filename.lower().split('.')[-1]
        mime_map = {
            'png': 'image/png',
            'jpg': 'image/jpeg',
            'jpeg': 'image/jpeg',
            'gif': 'image/gif',
            'webp': 'image/webp',
            'svg': 'image/svg+xml',
        }
        return mime_map.get(ext, 'application/octet-stream')

    def _embed_local_images(self, svg_content: str, svg_dir: Path) -> str:
        """将SVG中的外部图片引用转换为Base64内联格式，带重试机制。
        
        支持多种图片路径格式：
        - images/cover_bg.png
        - ../images/cover_bg.png
        - cover_bg.png（直接在images目录下）

        Args:
            svg_content: SVG文件内容
            svg_dir: SVG文件所在目录，用于解析相对路径

        Returns:
            处理后的SVG内容，外部图片已转换为Base64
        """
        import html
        import time
        
        # 获取 project_path（svg_dir 的父目录）
        project_path = svg_dir.parent
        
        # 图片目录：project_path / images
        images_dir = project_path / "images"
        
        # 匹配 href="xxx.png" 或 href="xxx.jpg" 等（排除已经是data:的引用）
        pattern = r'href="(?!data:)([^"]+\.(png|jpg|jpeg|gif|webp|svg))"'

        def replace_with_base64(match):
            img_path = match.group(1)

            # 解码XML/HTML实体（如 & -> &）
            img_path_decoded = html.unescape(img_path)

            # 提取文件名（去掉路径部分）
            img_filename = Path(img_path_decoded).name
            
            # 可能的图片路径列表（按优先级排列）
            possible_paths = [
                # 1. 直接在 images 目录下
                images_dir / img_filename,
                # 2. images/ + 原始路径（如果包含目录）
                images_dir / img_path_decoded if '/' in img_path_decoded else None,
                # 3. 原始路径（相对于 svg_dir）
                svg_dir / img_path_decoded,
            ]
            # 过滤掉 None
            possible_paths = [p for p in possible_paths if p is not None]
            
            # 重试逻辑：最多重试3次，每次间隔0.5秒
            max_retries = 3
            retry_delay = 0.5
            
            # 尝试所有可能的路径
            for attempt in range(max_retries):
                for full_path in possible_paths:
                    # 检查文件是否存在
                    if full_path.exists():
                        try:
                            # 读取图片文件并转换为Base64
                            with open(full_path, 'rb') as img_file:
                                img_bytes = img_file.read()

                            # 获取MIME类型
                            mime_type = self._get_mime_type(img_path_decoded, img_bytes)

                            # 转换为Base64
                            b64_data = base64.b64encode(img_bytes).decode('utf-8')

                            # 返回内联data URI
                            return f'href="data:{mime_type};base64,{b64_data}"'
                        except Exception as e:
                            # 读取失败，但继续尝试其他路径
                            logger.warning(f"Failed to read image {full_path}: {e}")
                            continue
                
                # 所有路径都试过但没找到，等待后重试
                if attempt < max_retries - 1:
                    time.sleep(retry_delay)
                else:
                    # 最后一次重试后仍不存在，保持原样
                    logger.warning(f"Image not found after {max_retries} attempts: {img_path}")
                    return match.group(0)
            
            return match.group(0)  # 兜底返回

        # 执行替换
        return re.sub(pattern, replace_with_base64, svg_content)


# 全局单例
preview_service = PreviewService()