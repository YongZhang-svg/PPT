# PPT Agent 前端

基于 Vue 3 的 PPT 生成管理前端，提供 AI PPT 生成、作品集管理和实时任务追踪。

## 技术栈

- **Vue 3** + Composition API
- **TypeScript**
- **Vite** — 构建工具
- **Element Plus** — UI 组件库
- **Pinia** — 状态管理
- **Axios** — HTTP 客户端
- **WebSocket** — 任务进度实时推送

## 项目结构

```
frontend/
├── src/
│   ├── api/
│   │   └── presentation.ts   # API 调用封装
│   ├── components/
│   │   ├── ChatInput.vue      # 聊天输入
│   │   ├── ChatMessages.vue   # 聊天消息
│   │   ├── QueueDialog.vue    # 排队弹窗
│   │   ├── SettingsPanel.vue  # 设置面板
│   │   └── SlidePreview.vue   # 幻灯片预览
│   ├── stores/
│   │   └── chat.ts            # Pinia 状态管理
│   ├── types/
│   │   └── index.ts           # TypeScript 类型定义
│   ├── views/
│   │   ├── HomeCardContainer.vue    # 首页
│   │   ├── FreeGenerateCard.vue     # 自由生成
│   │   ├── TemplateGenerateCard.vue # 模板生成
│   │   └── PortfolioCard.vue        # 作品集
│   ├── assets/                # 静态资源
│   ├── App.vue                # 根组件
│   └── main.ts                # 入口文件
├── public/
│   └── GuipAPI.xc2.js         # 外部 API 适配
├── index.html
├── package.json
├── vite.config.ts
└── tsconfig.json
```

## 功能模块

| 页面 | 功能 |
|------|------|
| **首页** | 任务统计、快速入口、运行中任务展示 |
| **自由生成** | 输入提示词生成 PPT，WebSocket 实时进度 |
| **模板生成** | 选择模板快速生成 |
| **作品集** | 历史任务管理、下载、删除、预览 |

## 开发

```bash
# 安装依赖
npm install

# 启动开发服务器
npm run dev

# 构建生产版本
npm run build
```

开发模式下默认在 `http://localhost:5173` 启动，API 请求通过 Vite proxy 代理到后端。

## Docker 部署

生产环境通过 Docker Compose 部署，前端容器使用 nginx 提供静态文件服务：

```yaml
frontend:
  image: nginx:alpine
  volumes:
    - ./frontend/dist:/usr/share/nginx/html
```

构建并推送前端镜像：

```bash
npm run build
docker compose -f docker-compose-glm.yml up -d frontend
```

## API 路径

前端所有 API 请求使用 `/ppt_agent/api/` 前缀，通过网关 nginx 统一路由：

| 路径 | 说明 |
|------|------|
| `POST /ppt_agent/api/tasks` | 创建任务 |
| `GET /ppt_agent/api/tasks/user/{name}` | 用户历史 |
| `WS /ppt_agent/api/ws/{task_id}` | 任务进度 |
| `GET /ppt_agent/api/tasks/{id}/download` | 下载 PPT |
# DeepPresenter Vue前端

这是DeepPresenter的Vue 3前端项目，提供现代化的用户界面。

## 快速开始

### 1. 安装依赖

```bash
cd /root/projects/PPTAgent/frontend
npm install
```

### 2. 启动开发服务器

```bash
npm run dev
```

前端将在 http://localhost:3000 启动

### 3. 启动后端API服务

在另一个终端：

```bash
cd /root/projects/PPTAgent
uv run uvicorn deeppresenter.server:app --reload --port 8000
```

后端API将在 http://localhost:8000 启动

### 4. 访问应用

浏览器打开 http://localhost:3000

Vite会自动将 `/api` 请求代理到后端 http://localhost:8000

## 构建生产版本

```bash
npm run build
```

构建后的文件会输出到 `dist/` 目录，可以被后端服务器直接提供。

## 项目结构

```
frontend/
├── src/
│   ├── types/          # TypeScript类型定义
│   │   └── index.ts
│   ├── App.vue         # 根组件
│   └── main.ts         # 入口文件
├── index.html
├── package.json
├── vite.config.ts      # Vite配置（包含API代理）
└── tsconfig.json       # TypeScript配置
```

## 技术栈

- Vue 3 + Composition API
- TypeScript
- Vite
- Element Plus (UI组件库)
- Pinia (状态管理)
- Axios (HTTP客户端)

## 开发说明

### API代理配置

`vite.config.ts` 中已配置API代理：

```typescript
server: {
  proxy: {
    '/api': {
      target: 'http://localhost:8000',
      changeOrigin: true,
      ws: true,  // WebSocket支持
    },
  },
}
```

所有 `/api/*` 请求会自动转发到后端，无需配置CORS。

### 环境变量

可以创建 `.env` 文件配置环境变量：

```env
VITE_API_URL=http://localhost:8000
```

## Docker部署

也可以使用Docker运行前端：

```bash
# 开发模式
docker compose --profile dev up -d

# 访问 http://localhost:3000
```

详细说明请查看项目根目录的 [DOCKER.md](../DOCKER.md)
