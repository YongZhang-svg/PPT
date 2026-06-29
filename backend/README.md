# PPT Agent 后端服务

基于 FastAPI 的 Python 后端服务，提供 PPT 生成任务管理、MinIO 对象存储代理和 WebSocket 实时推送。

## 技术栈

- **FastAPI** — Web 框架
- **PostgreSQL** — 任务存储
- **MinIO** — 对象存储（PPT/SVG 文件）
- **WebSocket** — 任务进度实时推送
- **psycopg2** — PostgreSQL 驱动

## 项目结构

```
backend/
├── api/              # API 路由
│   ├── tasks.py      # 任务 CRUD + 队列管理
│   ├── websocket.py  # WebSocket 连接管理
│   └── minio_proxy.py # MinIO 文件代理下载
├── core/
│   ├── config.py     # 全局配置
│   └── websocket_manager.py  # WebSocket 连接管理
├── models/
│   └── task_models.py  # 任务数据模型
├── services/
│   ├── agent.py      # Agent 执行服务
│   ├── task_store.py # PostgreSQL 任务存储
│   ├── minio.py      # MinIO 上传/下载
│   ├── queue.py      # 队列服务
│   ├── preview.py    # SVG 预览
│   ├── prompt.py     # 提示词增强
│   ├── file.py       # 文件上传处理
│   └── cleanup.py    # 清理服务
├── main.py           # 应用入口
└── worker.py         # 后台 Worker
```

## API 接口

| 路径 | 说明 |
|------|------|
| `POST /api/tasks` | 创建 PPT 生成任务 |
| `GET /api/tasks` | 任务列表 |
| `GET /api/tasks/count` | 任务统计 |
| `GET /api/tasks/{id}` | 任务详情 |
| `GET /api/tasks/{id}/download` | 下载 PPT 文件 |
| `GET /api/tasks/{id}/pages` | 获取 SVG 页面列表 |
| `GET /api/tasks/user/{login_name}` | 用户历史作品 |
| `GET /api/tasks/{id}/log` | 任务日志 |
| `DELETE /api/tasks/{id}` | 取消/删除任务 |
| `GET /api/minio/{bucket}/{path}` | MinIO 文件代理下载 |
| `WS /api/ws/{task_id}` | 任务进度 WebSocket |
| `WS /api/ws/queue/{task_id}` | 队列 WebSocket |

## 环境变量

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `DATABASE_URL` | `postgresql://ppt:ppt123@localhost:5432/ppt_agent` | 数据库连接 |
| `MACHINE_ID` | `node-local` | 节点标识 |
| `MAX_CONCURRENT` | `10` | 全局最大并发任务数 |
| `MAX_USER_CONCURRENT` | `3` | 单用户最大并发任务数 |
| `TASK_TIMEOUT` | `9000` | 任务超时秒数 |
| `MINIO_ENDPOINT` | — | MinIO 地址 |
| `MINIO_ACCESS_KEY` | — | MinIO 访问密钥 |
| `MINIO_SECRET_KEY` | — | MinIO 密钥 |
| `MINIO_BUCKET_NAME` | `ppt-files` | MinIO 存储桶 |

## 运行方式

### Docker（推荐）

```bash
docker compose -f docker-compose-glm.yml up -d
```

### 本地开发

```bash
# 安装依赖
pip install -r requirements.txt

# 启动服务（需先启动 PostgreSQL）
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```
