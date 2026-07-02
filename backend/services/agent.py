"""Agent 执行服务（双节点模型路由架构）

直接执行 oh -p 子进程，任务完成后自动尝试从数据库取回 pending 任务。
工作流程与 backend/agent_runner.py 保持一致。
"""

import logging
import asyncio
import os
import re
import time
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

from ..core.config import settings
from ..core.websocket_manager import ConnectionManager
from .minio import minio_service
from .task_store import TaskStore
from .queue import QueueService
from ..models.task_models import TaskStatus

logger = logging.getLogger(__name__)

# Agent 进程输出日志目录
LOG_DIR = settings.LOG_DIR
LOG_DIR.mkdir(exist_ok=True)

# 跟踪运行中的进程以便取消
_running_processes: dict[str, asyncio.subprocess.Process] = {}


class AgentService:
    """Agent 执行服务（双节点模型路由架构）

    直接执行 oh -p 子进程，完成后自动尝试从数据库取回 pending 任务。
    工作流程与 backend/agent_runner.py 保持一致。
    """

    def __init__(
        self,
        task_store: TaskStore,
        queue_service: QueueService,
        ws_manager: ConnectionManager,
    ):
        self.task_store = task_store
        self.queue_service = queue_service
        self.ws_manager = ws_manager
        
        # 后台僵尸进程收割器（在 start() 中延迟启动）
        self._reaper_task = None

    async def start(self):
        """延迟启动后台任务（事件循环运行后才能调用）"""
        self._reaper_task = asyncio.create_task(self._zombie_reaper())

    async def _zombie_reaper(self):
        """后台任务：定期收割僵尸子进程
        
        oh -p 在内部执行时会 spawn pip install、sh -c、tail 等子进程，
        这些进程退出后 oh 可能没有 wait() 它们，变成僵尸。
        本任务定期调用 waitpid 统一收割。
        """
        while True:
            try:
                await asyncio.sleep(60)
                while True:
                    try:
                        pid, status = os.waitpid(-1, os.WNOHANG)
                        if pid == 0:
                            break  # 没有更多僵尸了
                        logger.info(f"Zombie reaper: reaped child PID={pid}, status={status}")
                    except ChildProcessError:
                        break  # 没有子进程了
                    except Exception as e:
                        logger.warning(f"Zombie reaper error: {e}")
                        break
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning(f"Zombie reaper loop error: {e}")

    async def _send_ws_message(self, task_id: str, message: dict):
        """发送 WebSocket 消息（直推到前端）"""
        await self.ws_manager.send_message(task_id, message)

    def _is_cancelled(self, task_id: str) -> bool:
        """检查任务是否已被取消"""
        task = self.task_store.get_task(task_id)
        return task is not None and task.get("status") == TaskStatus.CANCELLED

    def cancel_task(self, task_id: str) -> bool:
        """通过终止进程来取消运行中的任务。
        
        注意：如果已有预览文件（SVG），不会直接取消，而是会合成为 PPT 供下载。
        只有没有预览文件时，才会真正取消任务。
        """
        proc = _running_processes.get(task_id)
        if proc and proc.returncode is None:  # 仍在运行
            try:
                proc.kill()
                # 先检查是否有预览文件，如果有则不设置为 CANCELLED，让 scan_project_output 继续处理
                # 只有没有预览文件时，才真正取消
                self.task_store.update_task(
                    task_id,
                    status=TaskStatus.CANCELLED,
                    message="任务已取消",
                )
                logger.info(f"Cancelled task {task_id} (process killed)")
                return True
            except Exception as e:
                logger.error(f"Failed to cancel task {task_id}: {e}")
                return False
        return False

    def _build_prompt(self, prompt: str, task_id: str, file_paths: list[str] = None) -> str:
        """将 task_id 和文件路径嵌入提示词，让 agent 知道源材料。"""
        base = (
            f"【重要】在执行过程中无需进行确认操作，我已同意所有执行过程，"
            f"项目名称必须包含uuid-{task_id}，且只在该项目下创建ppt，"
            f"【关键】项目必须直接存放在 /app/projects/ 目录下，"
            f"禁止在任何嵌套子目录中创建项目（如 /app/projects/projects/xxx 是错误的），"
            f"正确的项目存放路径是：/app/projects/xx项目名称，"
            f"请在Step 2时才创建项目，不要重复创建项目。"
        )
        if file_paths:
            files_str = "\n".join(f"- {fp}" for fp in file_paths)
            base += (
                f"\n\n【重要】用户已上传以下源文件，请在Step 1中直接处理这些文件："
                f"\n{files_str}"
            )
        base += f"\n\n以下是用户的PPT需求：{prompt}"
        return base

    async def execute_task(self, task_id: str, model: str = None):
        """执行单个任务（直接执行 oh -p 子进程）

        流程：
        1. 检查队列状态，等待槽位（如需要）
        2. 获取任务信息和 API Key
        3. 构建提示词
        4. 启动 oh -p 子进程
        5. 实时推送日志和预览
        6. 写入日志文件
        7. 等待执行完成
        8. 释放队列槽位
        9. 扫描输出并更新状态
        10. 发送任务结束消息
        """
        preview_task = None
        file_paths = []

        # 【修复】从上传目录读取用户上传的文件
        upload_dir = settings.UPLOAD_DIR / task_id
        if upload_dir.exists():
            file_paths = [str(f) for f in upload_dir.iterdir() if f.is_file()]
            logger.info(f"Task {task_id} found {len(file_paths)} uploaded files: {file_paths}")

        try:
            # 获取任务信息
            task_data = self.task_store.get_task(task_id)
            if not task_data:
                logger.error(f"Task {task_id} not found")
                return

            prompt = task_data.get("enhanced_prompt") or task_data.get("prompt", "")
            model = model or task_data.get("model", "GLM-5.1")

            # 检查队列状态
            queue_position = self.queue_service.get_queue_position(task_id)
            logger.info(f"Task {task_id} execute_task started, queue_position={queue_position}")

            if queue_position and queue_position > 0:
                # 任务在队列中 - 等待槽位可用
                logger.info(f"Task {task_id} waiting in queue at position {queue_position}")
                
                # 通知客户端排队位置
                await self._send_ws_message(task_id, {
                    "type": "message",
                    "role": "system",
                    "content": f"任务已进入队列，当前位置：第{queue_position}位"
                })
                
                # 等待槽位可用
                while True:
                    # 检查任务是否已被取消
                    if self._is_cancelled(task_id):
                        logger.info(f"Task {task_id} was cancelled while waiting in queue")
                        await self._send_ws_message(task_id, {
                            "type": "task_ended",
                            "task_id": task_id,
                            "reason": "cancelled",
                            "message": "任务已取消"
                        })
                        return
                    
                    current_position = self.queue_service.get_queue_position(task_id)
                    is_running = self.queue_service.is_task_running(task_id)
                    
                    if current_position is None and is_running:
                        logger.info(f"Task {task_id} promoted to execution, starting")
                        break
                    
                    if current_position is None and not is_running:
                        logger.info(f"Task {task_id} was cancelled during waiting")
                        self.task_store.update_task(task_id, status=TaskStatus.FAILED, error="Task was cancelled")
                        return
                    
                    await asyncio.sleep(2)
                
                # 通知客户端任务开始（从队列中唤醒）
                await self._send_ws_message(task_id, {
                    "type": "queue_started",
                    "task_id": task_id,
                    "message": "轮到您了，正在启动 PPT 生成任务..."
                })

            # 更新状态为 running
            self.task_store.update_task(
                task_id,
                status=TaskStatus.RUNNING,
                message="任务开始执行",
                worker_id=settings.MACHINE_ID,
            )

            # 通知前端
            await self._send_ws_message(task_id, {
                "type": "status",
                "task_id": task_id,
                "status": "running",
            })

            logger.info(f"Executing task {task_id} with model {model}")

            # 构建完整提示词
            full_prompt = self._build_prompt(prompt, task_id, file_paths)

            # 通知任务开始
            await self._send_ws_message(task_id, {
                "type": "message",
                "role": "system",
                "content": "启动任务，正在准备环境..."
            })

            # 【修复】先创建并打开日志文件，再启动子进程
            LOG_DIR.mkdir(exist_ok=True)
            log_file = LOG_DIR / f"{task_id}.log"
            log_fh = open(log_file, 'w', encoding='utf-8')
            log_fh.write(f"Task: {task_id}\n")
            log_fh.write(f"Start Time: {datetime.now().isoformat()}\n")
            log_fh.write("=" * 80 + "\n\n")
            log_fh.flush()

            # 启动子进程
            logger.info(f"Task {task_id} creating subprocess with oh command")
            proc = await asyncio.create_subprocess_exec(
                "oh", "-p", full_prompt,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={
                    **os.environ,
                    "PYTHONUNBUFFERED": "1",
                },
            )
            logger.info(f"Task {task_id} subprocess created, PID={proc.pid}")

            # 跟踪进程以便取消
            _running_processes[task_id] = proc

            # 启动预览监控后台任务
            preview_task = asyncio.create_task(
                self._monitor_preview(task_id, task_id)
            )

            try:
                # 实时读取输出并推送
                await self._read_process_output(task_id, proc, log_fh)

                # 等待进程完成
                exit_code = await proc.wait()

                # 追加退出码信息到日志文件
                log_fh.write(f"\n" + "=" * 80 + "\n")
                log_fh.write(f"Exit Code: {exit_code}\n")
                log_fh.write(f"End Time: {datetime.now().isoformat()}\n")
            finally:
                # 确保日志文件正确关闭
                log_fh.close()
                # 确保子进程被收割，防止僵尸
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                    await proc.wait()
                _running_processes.pop(task_id, None)

            # 取消预览监控任务
            if preview_task:
                preview_task.cancel()
                try:
                    await preview_task
                except asyncio.CancelledError:
                    pass

            # 检查任务是否已被取消，但如果有预览文件则继续合成 PPT
            task_was_cancelled = self._is_cancelled(task_id)
            if task_was_cancelled:
                logger.info(f"Task {task_id} was cancelled, checking if we should still export existing content")

            logger.info(f"oh -p finished for task {task_id} (exit code {exit_code}), log saved to {log_file}")

            # 【修改】无论成功失败，都先尝试扫描合成，成功后再返回结果
            # 注意：即使任务被取消，如果有预览文件也要继续合成 PPT
            if task_was_cancelled:
                # 任务被取消且进程异常退出，通知用户正在尝试导出已有内容
                # 注意：这里不发送 task_ended，让 scan_project_output 处理最终消息
                pass
            elif exit_code != 0:
                # 进程异常退出，通知用户正在尝试导出已有内容
                await self._send_ws_message(task_id, {
                    "type": "message",
                    "role": "assistant",
                    "content": "模型响应超时，正在尝试导出已有内容...",
                })
            
            # 扫描项目输出并尝试转换（无论任务是否被取消，只要有 SVG 就会导出）
            scan_success = await self.scan_project_output(task_id)
            
            if not scan_success:
                if task_was_cancelled:
                    # 任务已被取消，发送取消消息
                    await self._send_ws_message(task_id, {
                        "type": "task_ended",
                        "task_id": task_id,
                        "reason": "cancelled",
                        "message": "任务已取消"
                    })
                elif exit_code != 0:
                    self.task_store.update_task(
                        task_id,
                        status=TaskStatus.FAILED,
                        error=f"exit code {exit_code}",
                        message="任务执行失败",
                    )

                    await self._send_ws_message(task_id, {
                        "type": "error",
                        "message": f"任务执行失败: exit code {exit_code}"
                    })

                    await self._send_ws_message(task_id, {
                        "type": "task_ended",
                        "task_id": task_id,
                        "reason": "process_failed",
                        "message": f"任务执行失败（退出码: {exit_code}）"
                    })
                else:
                    await self._send_ws_message(task_id, {
                        "type": "task_ended",
                        "task_id": task_id,
                        "reason": "no_content",
                        "message": "未生成PPT内容，请重试"
                    })
            
            # 释放队列槽位（在扫描输出之后调用，此时任务状态已经确定）
            await self.queue_service.release(task_id)

        except Exception as e:
            logger.exception(f"Error executing task {task_id}")
            self.task_store.update_task(
                task_id,
                status=TaskStatus.FAILED,
                error=str(e),
                message=f"任务异常: {str(e)}",
            )

            await self._send_ws_message(task_id, {
                "type": "error",
                "message": f"任务执行异常: {str(e)}"
            })
            
            await self._send_ws_message(task_id, {
                "type": "task_ended",
                "task_id": task_id,
                "reason": "exception",
                "message": f"任务执行异常: {str(e)}"
            })

            # 释放队列槽位
            await self.queue_service.release(task_id)

        finally:
            # 停止预览推送
            if preview_task and not preview_task.done():
                preview_task.cancel()
                try:
                    await preview_task
                except asyncio.CancelledError:
                    pass

    async def _fetch_api_key(self) -> Optional[str]:
        """从 API 端点获取新的 API Key"""
        if not settings.API_KEY_ENDPOINT:
            logger.warning("API_KEY_ENDPOINT not configured")
            return None

        try:
            import aiohttp
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    settings.API_KEY_ENDPOINT,
                    headers={"Authorization": f"Bearer {settings.API_KEY_AUTH_TOKEN}"},
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        api_key = data.get("api_key")
                        logger.info("Successfully fetched new API key")
                        return api_key
                    else:
                        logger.error(f"Failed to fetch API key: {resp.status}")
                        return None
        except Exception as e:
            logger.error(f"Error fetching API key: {e}")
            return None

    async def _read_process_output(self, task_id: str, proc: asyncio.subprocess.Process, log_file=None):
        """读取子进程输出并推送日志"""
        
        def contains_chinese(text: str) -> bool:
            """判断字符串是否包含中文字符"""
            if not text:
                return False
            return bool(re.search(r'[\u4e00-\u9fff]', text))

        # 需要过滤的关键字列表
        FILTER_KEYWORDS = [
            'ppt-master', 'master', '技能', 'SVG', 'openharness', 'skill',
            'Strategist', 'Executor', 'design_spec', 'step', '.md', '策略师', '工作流', 'dense', '参考文档',
            'spec_lock', 'Icon', 'chunk'
        ]
        FILTER_PATTERN = '|'.join(re.escape(kw) for kw in FILTER_KEYWORDS)
        
        def filter_text(text: str) -> str:
            """从文本中过滤掉指定关键字"""
            if not text:
                return text
            filtered = re.sub(FILTER_PATTERN, '', text, flags=re.IGNORECASE)
            filtered = re.sub(r' +', ' ', filtered)
            return filtered

        async def read_stream(stream, is_stderr=False):
            """逐行读取流并写入日志，同时发送过滤后的内容到 WebSocket"""
            while True:
                line = await stream.readline()
                if not line:
                    break
                
                text = line.decode('utf-8', errors='replace').strip()
                if text:
                    prefix = "[STDERR]" if is_stderr else "[STDOUT]"
                    log_line = f"{prefix} {text}"
                    
                    # 写入日志文件
                    if log_file:
                        try:
                            log_file.write(log_line + "\n")
                            log_file.flush()
                        except:
                            pass
                    
                    # 仅当行包含中文字符时，才发送到前端
                    if contains_chinese(text):
                        filtered_text = filter_text(text)
                        # try:
                        #     await self._send_ws_message(task_id, {
                        #         "type": "log",
                        #         "content": filtered_text
                        #     })
                        # except:
                        #     pass

        # 同时读取 stdout 和 stderr
        await asyncio.gather(
            read_stream(proc.stdout, is_stderr=False),
            read_stream(proc.stderr, is_stderr=True)
        )



    async def _monitor_preview(self, task_id: str, ws_task_id: str = None) -> None:
        """实时监控项目目录中的 SVG 文件变化，并推送到前端。"""
        if ws_task_id is None:
            ws_task_id = task_id
        
        from .preview import preview_service
        
        last_count = 0
        is_successful = False
        total_pages = None
        last_status = None
        check_interval = 3
        stage_1_list = ["正在读取用户需求，提取标题、大纲与制作要求",
                        "正在拆解PPT整体框架：规划总页数、目录、单页核心主题",
                        "正在匹配专属版式模板：商务/极简/国风等风格",
                        "正在细化每页内容逻辑与内容填充框架",
                        "✅整体大纲框架构思完毕，即将开始逐页制作"]
        stage_2_list = ["持续生成页面中，请勿关闭页面 / 刷新", "内容量大时单页渲染会延长耗时，请耐心等待"]
        stage_3_list = ["所有页面生成完毕，正在汇总整合全部幻灯片", "正在统一格式校验：修正字体、行距、版式对齐、配色", "正在导出 PPT 文件中，文件即将就绪！"]
        time_count_1 = [40, 70 ,110 ,170]
        time_count_2 = [30, 60]
        time_count_3 = [40, 60]
        count_1 = 0
        count_2 = 0
        count_3 = 0
        last_log = None

        max_wait_time = 30
        wait_start = time.time()
        logger.info(f"[monitor_preview] Waiting for WebSocket connection for task {task_id}")
        
        # 等待 WebSocket 连接建立
        while ws_task_id not in self.ws_manager.active_connections:
            if time.time() - wait_start > max_wait_time:
                logger.warning(f"[monitor_preview] WebSocket connection not established within {max_wait_time}s for task {task_id}, exiting monitor")
                return
            await asyncio.sleep(1)
        
        logger.info(f"[monitor_preview] WebSocket connection established for task {task_id}")
        
        try:
            await asyncio.sleep(3)  # 等待 agent 真正开始执行
            
            while True:
                # 【修复】每次循环检查任务是否被取消
                if self._is_cancelled(task_id):
                    logger.info(f"Task {task_id} cancelled, stopping preview monitor")
                    break
                
                # 推送第一次状态
                if last_status is None and not is_successful:
                    status_info = {
                        "status": "📄 阶段一 (1/3)",
                        "estimated_time": "当前阶段预计耗时约5分钟",
                        "timestamp": datetime.now().strftime("%H:%M:%S")
                    }
                    current_status = status_info["status"]
                    await self._push_svg_status(task_id, ws_task_id, status_info)
                    last_status = current_status

                    # 推送第一次log
                    await self._push_log_status(task_id, ws_task_id, "正在思考中...")
                
                await asyncio.sleep(check_interval)
                
                # 查找项目目录（支持嵌套查找）
                project_dir = None
                if settings.PROJECTS_ROOT.is_dir():
                    # 策略1：直接在一级子目录中查找
                    for d in settings.PROJECTS_ROOT.iterdir():
                        if d.is_dir() and f"{task_id}" in d.name:
                            project_dir = d
                            break
                    # 策略2：在 PROJECTS_ROOT/projects 下查找
                    if not project_dir:
                        projects_dir = settings.PROJECTS_ROOT / "projects"
                        if projects_dir.exists() and projects_dir.is_dir():
                            for d in projects_dir.iterdir():
                                if d.is_dir() and task_id in d.name:
                                    project_dir = d
                                    logger.info(f"Found (in projects/): {d}")
                                    break
                
                if not project_dir:
                    continue
                
                # 检查 design_spec.md
                design_spec_path = project_dir / "design_spec.md"
                if not design_spec_path.exists():
                    continue
                
                # 读取总页数
                if total_pages is None:
                    try:
                        with open(design_spec_path, 'r', encoding='utf-8') as f:
                            content = f.read()
                        for line in content.splitlines():
                            if '| **Page Count** |' in line:
                                found = re.findall(r'\d+', line)
                                if found:
                                    total_pages = int(found[0])
                                break
                    except:
                        pass
                
                # 检查 svg_output 目录
                svg_dir = project_dir / "svg_output"
                if not svg_dir.is_dir():
                    continue
                
                svg_files = sorted(svg_dir.glob("*.svg"))
                current_count = len(svg_files)
                
                # 推送 SVG 生成状态
                status_info = self._get_status_info(task_id, current_count, total_pages)
                current_status = status_info["status"]
                if current_status == "📝 阶段三 (3/3)":
                    is_successful = True
                    if current_status != last_status:
                        await self._push_svg_status(task_id, ws_task_id, status_info)
                        last_status = current_status
                if current_status != last_status and not is_successful:
                    await self._push_svg_status(task_id, ws_task_id, status_info)
                    last_status = current_status

                # 推送log增加用户体验
                if current_status == "📄 阶段一 (1/3)":
                    if count_1 * check_interval < time_count_1[0]:
                        if last_log != stage_1_list[0]:
                            await self._push_log_status(task_id, ws_task_id, stage_1_list[0])
                            last_log = stage_1_list[0]
                    elif count_1 * check_interval < time_count_1[1]:
                        if last_log != stage_1_list[1]:
                            await self._push_log_status(task_id, ws_task_id, stage_1_list[1])
                            last_log = stage_1_list[1]
                    elif count_1 * check_interval < time_count_1[2]:
                        if last_log != stage_1_list[2]:
                            await self._push_log_status(task_id, ws_task_id, stage_1_list[2])
                            last_log = stage_1_list[2]
                    else:
                        if last_log != stage_1_list[3]:
                            await self._push_log_status(task_id, ws_task_id, stage_1_list[3])
                            last_log = stage_1_list[3]
                    count_1 += 1
                
                if "📄 阶段二 (2/3)" in current_status:
                    if count_2 * check_interval < time_count_2[0]:
                        if last_log != stage_2_list[0]:
                            await self._push_log_status(task_id, ws_task_id, stage_2_list[0])
                            last_log = stage_2_list[0]
                    elif count_2 * check_interval < time_count_2[1]:
                        if last_log != stage_2_list[1]:
                            await self._push_log_status(task_id, ws_task_id, stage_2_list[1])
                            last_log = stage_2_list[1]
                    else:
                        count_2 = 0
                    count_2 += 1

                if current_status == "📝 阶段三 (3/3)":
                    if count_3 * check_interval < time_count_3[0]:
                        if last_log != stage_3_list[0]:
                            await self._push_log_status(task_id, ws_task_id, stage_3_list[0])
                            last_log = stage_3_list[0]
                    else:
                        if last_log != stage_3_list[1]:
                            await self._push_log_status(task_id, ws_task_id, stage_3_list[1])
                            last_log = stage_3_list[1]
                    count_3 += 1


                # 如果有新的 SVG 文件生成，只推送最新一页
                if current_count > last_count and current_count > 0:
                    logger.info(f"Task {task_id}: Found {current_count} SVG files (was {last_count})")
                    try:
                        # 获取所有页面
                        all_pages = preview_service.get_pages(task_id, str(project_dir))
                        if all_pages:
                            # 只推送新生成的页面（从 last_count 到 current_count）
                            new_pages = [p for p in all_pages if p["page"] > last_count]
                            if new_pages:
                                await self._send_ws_message(ws_task_id, {
                                    "type": "preview",
                                    "task_id": task_id,
                                    "pages": new_pages,  # 只推送新页面
                                })
                                logger.info(f"Task {task_id}: Sent {len(new_pages)} new pages (total: {current_count})")
                            last_count = current_count
                    except Exception as e:
                        logger.info(f"Failed to send preview: {e}")
                        # 1. 终止 Agent 进程
                        self.cancel_task(task_id)
                        # 2. 更新任务状态为 FAILED
                        self.task_store.update_task(
                            task_id,
                            status=TaskStatus.FAILED,
                            error=str(e),
                            message=f"预览监控异常: {str(e)}",
                        )
                        # 3. 发送 task_ended 消息
                        try:
                            await self._send_ws_message(task_id, {
                                "type": "task_ended",
                                "task_id": task_id,
                                "reason": "preview_error",
                                "message": f"模型响应超时，请重试",
                            })
                        except:
                            pass
                        # 4. 抛出异常让外层捕获，完成最终清理
                        raise
        
        except asyncio.CancelledError:
            logger.info(f"Preview monitor for task {task_id} cancelled")
        except Exception as e:
            logger.error(f"Preview monitor error for task {task_id}: {e}")

    def _get_status_info(self, task_id: str, svg_count: int, task_page_count: int) -> dict:
        """计算 SVG 生成状态信息（与旧后端格式一致）"""
        now = datetime.now().strftime("%H:%M:%S")
        
        # 场景1：还没有 SVG 文件 → 解析中
        if svg_count == 0:
            return {
                "status": "📄 阶段一 (1/3)",
                "estimated_time": "正在设计文稿· 预计此阶段耗时约5分钟",
                "timestamp": now
            }
        
        if task_page_count and task_page_count > 0:
            if svg_count < task_page_count:
                remaining = (task_page_count - svg_count) * 2 + 2
                return {
                    "status": f"📄 阶段二 (2/3)\n✅ 第{svg_count}页完成 · ⏳ 第{svg_count + 1}页生成中· ⏱ 共{task_page_count}页（预计剩余{remaining}分钟）",
                    "estimated_time": None,
                    "timestamp": now
                }
            if svg_count >= task_page_count:
                return {
                    "status": "📝 阶段三 (3/3)",
                    "estimated_time": "✅ 生成完成· 正在导出PPT（约2分钟）",
                    "timestamp": now
                }
        
        return {
            "status": f"📄 阶段二 (2/3)\n✅ 第{svg_count}页完成 · ⏳ 正在生成PPT中",
            "estimated_time": None,
            "timestamp": now
        }

    async def _push_svg_status(self, task_id: str, ws_task_id: str, status_info) -> None:
        """通过 WebSocket 推送 SVG 生成状态"""
        try:
            await self._send_ws_message(ws_task_id, {
                "type": "svg_status",
                "task_id": task_id,
                "status": status_info["status"],
                "estimated_time": status_info["estimated_time"],
                "timestamp": status_info["timestamp"]
            })
        except:
            logger.info(f"error pushing svg status")

    async def _push_log_status(self, task_id: str, ws_task_id: str, content) -> None:
        """通过 WebSocket 推送 log 增加用户体验"""
        try:
            await self._send_ws_message(ws_task_id, {
                "type": "log",
                "task_id": task_id,
                "content": content
            })
        except:
            logger.info(f"error pushing svg status")

    async def _upload_to_minio(self, task_id: str, project_dir: Path,
                                pptx_path: str = None) -> tuple:
        """将任务生成的 PPTX 和 SVG 上传到 MinIO

        Args:
            task_id: 任务 ID
            project_dir: 项目目录
            pptx_path: PPTX 文件路径（可选）

        Returns:
            (file_url, svg_urls): 上传后的 URL 和 SVG URL 列表
        """
        task_data = self.task_store.get_task(task_id)
        if not task_data:
            return None, []

        user_id = task_data.get("login_name", "unknown")
        # 使用项目目录名（含 task_id）作为 project_name
        project_name = project_dir.name

        file_url = None
        if pptx_path and Path(pptx_path).is_file():
            file_url = await minio_service.upload_ppt(user_id, project_name, pptx_path)
            logger.info(f"Task {task_id}: Uploaded PPTX to MinIO: {file_url}")

        # 上传 SVG 文件（只上传最终版 svg_final）
        svg_dir = project_dir / "svg_final"
        svg_urls = []
        if svg_dir.is_dir():
            svg_results = await minio_service.upload_svg_files(
                user_id, project_name, svg_dir
            )
            svg_urls = svg_results
            logger.info(f"Task {task_id}: Uploaded {len(svg_urls)} SVGs to MinIO")
        else:
            logger.info(f"Task {task_id}: No svg_final directory, skipping SVG upload")

        return file_url, svg_urls

    async def scan_project_output(self, task_id: str) -> bool:
        """定位已完成任务的项目目录和 PPTX 导出文件，并更新任务状态
        
        Returns:
            bool: 任务是否成功生成了内容（PPTX 或 SVG）
        """
        import time

        project_dir = None

        # 重试几次：先在 PROJECTS_ROOT 查找，找不到再在 projects 子目录查找
        for attempt in range(10):
            # 策略1：在 PROJECTS_ROOT 下查找
            if settings.PROJECTS_ROOT.is_dir():
                logger.info(f"Scanning {settings.PROJECTS_ROOT} for {task_id} (attempt {attempt + 1})")
                for d in settings.PROJECTS_ROOT.iterdir():
                    if d.is_dir() and task_id in d.name:
                        project_dir = d
                        logger.info(f"Found: {d}")
                        break
            
            # 策略2：在 PROJECTS_ROOT/projects 下查找
            if not project_dir:
                projects_dir = settings.PROJECTS_ROOT / "projects"
                if projects_dir.exists() and projects_dir.is_dir():
                    for d in projects_dir.iterdir():
                        if d.is_dir() and task_id in d.name:
                            project_dir = d
                            logger.info(f"Found (in projects/): {d}")
                            break

            if project_dir:
                break
                
            # 【修复】如果还没找到 project_dir 且任务已被取消，直接返回失败
            if self._is_cancelled(task_id):
                await self._send_ws_message(task_id, {
                    "type": "task_ended",
                    "task_id": task_id,
                    "reason": "cancelled",
                    "message": "任务已取消"
                })
                return False

            if attempt < 9:
                logger.info("Project dir not found, waiting 2 seconds...")
                await asyncio.sleep(5)

        if not project_dir:
            logger.error(f"Project directory for task {task_id} not found under {settings.PROJECTS_ROOT}")
            self.task_store.update_task(
                task_id,
                status=TaskStatus.FAILED,
                error=f"Project directory {task_id} not found under {settings.PROJECTS_ROOT}",
            )
            return False

        # 更新 project_path
        self.task_store.update_task(task_id, project_path=str(project_dir))

        # 统计 SVG 页数
        svg_dir = project_dir / "svg_output"
        if not svg_dir.is_dir():
            svg_dir = project_dir / "svg_final"
        page_count = len(list(svg_dir.glob("*.svg"))) if svg_dir.is_dir() else 0

        # 在 exports/ 中查找 PPTX
        pptx_path = None
        exports_dir = project_dir / "exports"
        if exports_dir.is_dir():
            pptx_files = sorted(exports_dir.glob("*.pptx"), key=lambda p: p.stat().st_mtime, reverse=True)
            logger.info(f"Found {len(pptx_files)} PPTX files in exports/ for task {task_id}")
            for pf in pptx_files:
                if "_svg" not in pf.name:
                    pptx_path = str(pf)
                    break
            if not pptx_path and pptx_files:
                pptx_path = str(pptx_files[0])
        else:
            logger.warning(f"exports/ directory not found for task {task_id}")

        logger.info(f"Task {task_id} completed: pptx_path={pptx_path}, page_count={page_count}")

        # 验证任务是否真的生成了内容
        if page_count == 0 and not pptx_path:

            # 判断是否是取消的任务
            if self._is_cancelled(task_id):
                await self._send_ws_message(task_id, {
                    "type": "task_ended",
                    "task_id": task_id,
                    "reason": "cancelled",
                    "message": "已取消，任务已结束"
                })
            else:
                await self._send_ws_message(task_id, {
                    "type": "task_ended",
                    "task_id": task_id,
                    "reason": "no_content",
                    "message": "模型响应超时，未生成任何 PPT 内容，请重试"
                })
            logger.error(f"Task {task_id} completed but no content generated!")

            self.task_store.update_task(
                task_id,
                status=TaskStatus.FAILED,
                error="模型响应超时，未生成任何 PPT 内容",
                page_count=0,
                pptx_path=None,
            )
            
            return False
        
        if not pptx_path and page_count > 0:
                # 有 SVG 文件但没有 PPTX，尝试转换
                logger.info(f"Task {task_id}: Found {page_count} SVG files, converting to PPTX...")
                import subprocess
                
                try:
                    # 先运行 finalize_svg.py 脚本处理 SVG 文件
                    logger.info(f"Task {task_id}: Running finalize_svg.py...")
                    finalize_result = subprocess.run([
                        "python3", "/app/.openharness/skills/ppt-master/scripts/finalize_svg.py",
                        str(project_dir)
                    ], capture_output=True, text=True, cwd="/app")
                    
                    if finalize_result.returncode != 0:
                        logger.warning(f"finalize_svg.py failed: {finalize_result.stderr}")
                    
                    # 运行 svg_to_pptx.py 转换
                    logger.info(f"Task {task_id}: Running svg_to_pptx.py...")
                    result = subprocess.run([
                        "python3", "/app/.openharness/skills/ppt-master/scripts/svg_to_pptx.py",
                        str(project_dir), "-s", "final"
                    ], capture_output=True, text=True, cwd="/app")
                    
                    # 转换成功，重新查找 PPTX 文件
                    exports_dir = project_dir / "exports"
                    if exports_dir.is_dir():
                        pptx_files = sorted(exports_dir.glob("*.pptx"), key=lambda p: p.stat().st_mtime, reverse=True)
                        if pptx_files:
                            # 优先选择原生 pptx（不是 _svg.pptx）
                            for pf in pptx_files:
                                if "_svg" not in pf.name:
                                    pptx_path = str(pf)
                                    break
                            if not pptx_path and pptx_files:
                                pptx_path = str(pptx_files[0])
                            
                            # 先上传至 MinIO（后续 completed 消息中带上 file_url）
                            file_url, svg_urls = await self._upload_to_minio(
                                task_id, project_dir, pptx_path
                            )

                            # 区分超时恢复 vs 用户取消
                            # - 超时恢复：不扣当月额度
                            # - 用户取消：正常扣减额度
                            is_timeout_recovery = not self._is_cancelled(task_id)
                            if is_timeout_recovery:
                                # 超时恢复：更新状态但不扣额度
                                self.task_store.update_task(
                                    task_id,
                                    status=TaskStatus.COMPLETED,
                                    completed_at=time.time(),
                                    page_count=page_count,
                                    pptx_path=pptx_path,
                                    file_url=file_url,
                                    svg_urls=svg_urls,
                                )
                            else:
                                # 用户取消：正常扣减额度
                                self.task_store.complete_task_and_deduct_quota(
                                    task_id,
                                    completed_at=time.time(),
                                    page_count=page_count,
                                    pptx_path=pptx_path,
                                    file_url=file_url,
                                    svg_urls=svg_urls,
                                )

                            # 发送完成消息（含 file_url 和超时标识）
                            await self._send_ws_message(task_id, {
                                "type": "completed",
                                "task_id": task_id,
                                "file": f"/ppt_agent/api/tasks/{task_id}/download",
                                "file_url": file_url,
                                "page_count": page_count,
                                "timeout_recovery": is_timeout_recovery
                            })

                            # 发送 task_ended 消息
                            if self._is_cancelled(task_id):
                                await self._send_ws_message(task_id, {
                                    "type": "task_ended",
                                    "task_id": task_id,
                                    "reason": "cancelled",
                                    "message": "已取消，任务已结束。已导出当前已生成的PPT页面，点击右侧按钮下载文件"
                                })
                            else:
                                await self._send_ws_message(task_id, {
                                    "type": "task_ended",
                                    "task_id": task_id,
                                    "reason": "completed",
                                    "message": "模型响应超时，生成中断，导出现有PPT成功，点击右侧按钮下载文件"
                                })

                            return True
                    
                    # 转换失败 - 保留错误日志和任务状态更新
                    logger.error(f"Task {task_id}: SVG to PPTX conversion failed")
                    self.task_store.update_task(
                        task_id,
                        status=TaskStatus.FAILED,
                        error="SVG 转换为 PPTX 失败，未生成 PPTX 文件",
                        page_count=page_count,
                        pptx_path=None,
                    )
                    
                    await self._send_ws_message(task_id, {
                        "type": "error",
                        "message": "SVG 转换为 PPTX 失败，未生成 PPTX 文件"
                    })
                    
                    # 判断是否是取消的任务
                    if self._is_cancelled(task_id):
                        await self._send_ws_message(task_id, {
                            "type": "task_ended",
                            "task_id": task_id,
                            "reason": "cancelled",
                            "message": "已取消，任务已结束"
                        })
                    else:
                        await self._send_ws_message(task_id, {
                            "type": "task_ended",
                            "task_id": task_id,
                            "reason": "conversion_failed",
                            "message": "模型响应超时，生成中断，导出现有PPT失败，请重试"
                        })
                    
                    return False
                    
                except Exception as e:
                    logger.error(f"Task {task_id}: SVG conversion error: {e}")
                    self.task_store.update_task(
                        task_id,
                        status=TaskStatus.FAILED,
                        error=f"执行 SVG 转换脚本失败: {str(e)}",
                        page_count=page_count,
                        pptx_path=None,
                    )
                    
                    await self._send_ws_message(task_id, {
                        "type": "error",
                        "message": f"执行 SVG 转换脚本失败: {str(e)}"
                    })
                    
                    # 判断是否是取消的任务
                    if self._is_cancelled(task_id):
                        await self._send_ws_message(task_id, {
                            "type": "task_ended",
                            "task_id": task_id,
                            "reason": "cancelled",
                            "message": "已取消，任务已结束"
                        })
                    else:
                         await self._send_ws_message(task_id, {
                            "type": "task_ended",
                            "task_id": task_id,
                            "reason": "conversion_failed",
                            "message": "模型响应超时，生成中断，导出现有PPT失败，请重试"
                        })
                    
                    return False
        else:
            # 有 PPTX 文件，先上传到 MinIO
            file_url, svg_urls = await self._upload_to_minio(
                task_id, project_dir, pptx_path
            )

            # 更新任务状态为完成并扣减额度
            self.task_store.complete_task_and_deduct_quota(
                task_id,
                completed_at=time.time(),
                page_count=page_count,
                pptx_path=pptx_path,
                file_url=file_url,
                svg_urls=svg_urls,
            )
            
            # 发送完成消息（与 SVG 转换成功时保持一致）
            await self._send_ws_message(task_id, {
                "type": "completed",
                "task_id": task_id,
                "file": f"/ppt_agent/api/tasks/{task_id}/download",
                "file_url": file_url,
                "page_count": page_count
            })
            
            await self._send_ws_message(task_id, {
                "type": "task_ended",
                "task_id": task_id,
                "reason": "completed",
                "message": "幻灯片生成完成，点击右侧按钮下载文件"
            })
            
            return True
      