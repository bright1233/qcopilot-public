> 个人复现项目：本仓库为作者个人复现实现，用于学习与作品展示，不包含任何公司代码与数据。

# QCopilot 地矿智能体助手

QCopilot 是面向地质、矿产与地学空间数据场景的智能工作台。项目由 Vue 3 前端、FastAPI 后端、GIS/Workflow/RAG/Report/MCP/Mission 运行时和部署材料组成。

## 当前状态

- 核心能力已覆盖项目工作台、数据查询、知识库、工作流、报告、MCP、Mission、记忆、链路追踪和评测中心。
- Stage 9.5 管理员级封版报告标记为 `COMPLETE`，Stage 9 标记为 `SEALED`，Stage 10 尚未开始；详见 [`docs/STAGE_9_5_REPORT.md`](docs/STAGE_9_5_REPORT.md)。
- Docker/Kubernetes 交付材料已准备，Kubernetes 运行时仍是 `NOT_DEPLOYED`；详见 [`deploy/README.md`](deploy/README.md)。
- 面试演示与正式生产配置仍需按最新执行记录完成管理员配置和人工验收；不要把历史计划文档当作当前状态来源。

## 快速开始

### 前端

```powershell
npm install
Copy-Item .env.example .env.local
npm run dev
```

默认前端端口为 `5177`。前端默认使用 API 模式；演示 Mock 模式必须显式设置 `VITE_API_MODE=mock`，生产构建禁止无意使用 Mock 数据。

### 后端开发模式

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.development.example .env
python run_windows.py --host 127.0.0.1 --port 8001 --profile development
```

开发模式使用内存 Repository、Local Workflow Executor 和 Mock LLM，不需要 PostgreSQL、RabbitMQ 或真实模型密钥。

### 后端生产模式

```powershell
cd backend
Copy-Item .env.production.example .env.production
# 填写 PostgreSQL、RabbitMQ、认证密钥、LLM 和 CORS 配置
python run_windows.py --host 127.0.0.1 --port 8002 --profile production
```

生产模式必须显式使用 PostgreSQL、Celery、持久化 Artifact 和真实 LLM 配置；依赖不完整时 `/ready` 应返回 `503`，不会静默降级。

Swagger：<http://127.0.0.1:8002/docs>  
健康检查：<http://127.0.0.1:8002/health>  
就绪检查：<http://127.0.0.1:8002/ready>

## 常用检查

```powershell
# 根目录
npm run type-check
npm run lint
npm run format:check
npm run build

# backend 目录
uv lock --check
ruff check .
pytest -q
python -m app.evals.runner
```

数据库迁移需在 `backend` 目录、使用同一份运行配置执行：

```powershell
alembic upgrade head
```

## 项目结构

```text
QCopilot/
├─ src/                 Vue 前端源码
├─ backend/app/         FastAPI、领域运行时与服务
├─ backend/tests/       后端测试与契约测试
├─ backend/alembic/     数据库迁移
├─ backend/scripts/     场景导入、Smoke、E2E 和验收脚本
├─ scripts/             Windows 启停、运行检查与前端审计脚本
├─ data/                洪雅、招远等业务场景数据
├─ runtime/             根目录运行产物、证据、日志和 QA 输出
├─ backend/runtime/     后端专项运行证据与 Worker 日志
├─ docs/                架构、领域、阶段报告与执行记录
├─ design/              设计稿与产品页面参考图
└─ deploy/              Docker Compose、Dockerfile 和 Kubernetes 材料
```

详细边界见 [`docs/PROJECT_STRUCTURE.md`](docs/PROJECT_STRUCTURE.md)，文档导航见 [`docs/README.md`](docs/README.md)。

## 前端功能入口

- `/projects`：项目列表与项目创建
- `/project/:projectId`：项目工作台，包含地图、图层、Copilot、问数、知识库、工作流和报告联动
- `/data`、`/knowledge`、`/workflows`、`/reports`、`/mcp`：管理中心
- `/missions`、`/memory`、`/agent-traces`、`/evaluation`、`/demo`：运行治理与演示入口
- `/settings`：模型、用户、角色和系统设置

页面通过 `src/services` 调用 API/Mock Adapter，不直接在组件内调用 Axios；Pinia Store 位于 `src/stores`。

## 运行与数据边界

- `src/`、`backend/app/`、迁移、测试和脚本是源代码，修改需保持接口契约。
- `data/` 是业务场景数据，不应与测试临时文件混放。
- `runtime/` 和 `backend/runtime/` 是可再生运行产物；日志、PDF/DOCX QA、临时 Artifact 和服务快照不放在项目根目录。
- 密钥只放在本地 `.env` / `.env.production` 或外部 Secret Store；提交模板只放占位符。
- 生产前端使用 `VITE_API_MODE=api` 与实际 `VITE_API_BASE_URL`；Mock 只能用于显式开发/演示。

运行产物约定见 [`runtime/README.md`](runtime/README.md)，后端证据约定见 [`backend/runtime/README.md`](backend/runtime/README.md)。

## 演示路径

1. 打开 `/projects` 并进入“胶东金矿找矿预测项目”。
2. 在项目工作台右侧选择“智能问数”。
3. 发送“查询胶东地区成矿概率大于 0.6 的区域”。
4. 在查询结果卡点击“添加到地图”，检查结果图层与地图联动。

更完整的演示说明见 [`src/views/Demo/DemoGuideView.vue`](src/views/Demo/DemoGuideView.vue) 和 [`docs/OPERATOR_SKILLS_DEVELOPMENT.md`](docs/OPERATOR_SKILLS_DEVELOPMENT.md)。
