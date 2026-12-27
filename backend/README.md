# QCopilot FastAPI Backend

QCopilot 后端支持显式 development/demo 模式和 production/API 模式。production 模式必须使用 PostgreSQL、Celery、真实 LLM 配置和持久化 Artifact；缺少依赖时 `/ready` 返回 503，不得静默降级到 Memory/Local/Mock。

## 环境

- Python 3.11+（当前开发环境 Python 3.12）
- FastAPI + Uvicorn
- Pydantic v2 / pydantic-settings
- SQLAlchemy 2 / Alembic
- PostgreSQL + psycopg 3
- PostgreSQL 18 + PostGIS 3.6（Stage 4 本地种子环境）
- SQLGlot（PostgreSQL AST Guard）
- LangGraph PostgreSQL Checkpoint（可选）

## 安装

依赖解析由 `uv.lock` 固定。修改 `pyproject.toml` 后必须在 `backend` 目录执行 `uv lock`，并在提交前执行 `uv lock --check`。

```bash
cd backend
python -m venv .venv
# Windows PowerShell
.\\.venv\\Scripts\\Activate.ps1
pip install -e ".[dev]"
```

## 配置与启动

```bash
copy .env.example .env
python run_windows.py --host 127.0.0.1 --port 8002 --profile production
```

生产配置必须显式使用 PostgreSQL、Celery 和真实模型；缺少依赖时 `/ready` 返回 `503`，不会静默降级到 Memory/Local/Mock。仅在本地演示时显式使用 development profile：

```bash
python run_windows.py --profile development
```

生产环境在 `backend/.env` 配置：

```env
DATABASE_URL=postgresql+psycopg://<user>:<password>@localhost:5432/<database>
QCOPILOT_REPOSITORY=postgres
LANGGRAPH_CHECKPOINTER=postgres
QCOPILOT_LLM_MODE=hybrid
```

迁移命令（必须使用同一份 `.env`）：

```bash
alembic upgrade head
alembic downgrade -1
alembic upgrade head
```

Stage 3.5 新增表：Conversation、Message、Task、TaskStep、AgentRun、WorkflowPlan、Confirmation、ToolCall、LLMCallLog、TaskEvent。

Stage 4 数据查询配置：

```env
STAGE4_DATABASE_URL=postgresql+psycopg://<user>:<password>@localhost:5432/<database>
REPORT_DATABASE_URL=postgresql+psycopg://<user>:<password>@localhost:5432/<database>
STAGE4_SCHEMA_NAME=qcopilot_stage4
DATA_QUERY_DEFAULT_LIMIT=200
DATA_QUERY_MAX_LIMIT=2000
QUERY_MAX_PLAN_COST=100000
QUERY_MAX_ESTIMATED_ROWS=100000
QUERY_STATEMENT_TIMEOUT_MS=15000
```

Stage 4 本地 PostGIS 种子与 Schema Registry：

```bash
python -m scripts.seed_stage4
alembic upgrade head
python -m scripts.provision_stage4_readonly
python -c "from app.data_query.catalog import SchemaRegistry; print(SchemaRegistry().refresh('stage4-postgis-local', mode='full'))"
```

种子脚本只用于开发初始化，会在隔离的 `qcopilot_stage4` schema 内重建测试行；查询执行器不会调用 DDL、TRUNCATE 或写入路径。查询 API 为：

```text
GET  /api/v1/data-sources
GET  /api/v1/data-sources/{id}/schema
POST /api/v1/data-sources/{id}/schema/refresh
GET  /api/v1/query-results/{result_id}?project_id=...
GET  /api/v1/query-results/{result_id}/features?project_id=...&offset=0&limit=100
```

`data.query` 的执行链固定为 QueryIntent → Schema Retriever/Resolver → DataQueryPlan → 确定性/混合 SQL → SQLGlot Guard → Permission/Cost Guard → read-only transaction → QueryResult Store。所有项目过滤、用户值和 LIMIT 均通过受控计划与参数绑定处理；Executor 可在事务内切换到 `qcopilot_query` 并设置 `qcopilot.project_id`，PostgreSQL RLS 作为第二层项目隔离。

## Stage 7.5 真实 GIS Workflow 验证

真实 Workflow 探针必须与 API/Worker 使用同一套 PostgreSQL 和制品目录。否则宿主机 PostgreSQL 与 Compose PostgreSQL 的种子 Artifact ID 可能不同，Worker 会把输入判定为不可用。

宿主机直接运行时，设置与 Backend 相同的 `DATABASE_URL`、`QCOPILOT_ARTIFACT_ROOT` 和管理员密码：

```powershell
$env:DATABASE_URL = "postgresql+psycopg://<user>:<password>@localhost:5432/<database>"
$env:QCOPILOT_ARTIFACT_ROOT = "D:\QCopilot\runtime\artifacts"
$env:QCOPILOT_TEST_ADMIN_PASSWORD = "<admin-password>"
$env:QCOPILOT_STAGE75_API = "http://127.0.0.1:8000/api/v1"
python scripts/stage7_5_workflow_probe.py
```

在 Compose 中验证时，镜像不要求携带仓库脚本；可从宿主机把当前脚本通过标准输入交给 Backend 容器，并使用容器内的数据库与制品目录：

```powershell
$env:QCOPILOT_TEST_ADMIN_PASSWORD = "<admin-password>"
$script = Get-Content backend/scripts/stage7_5_workflow_probe.py -Raw
$script | docker compose -f deploy/docker/docker-compose.yml exec -T `
  -e QCOPILOT_STAGE75_API=http://127.0.0.1:8000/api/v1 `
  -e QCOPILOT_STAGE75_EVIDENCE_DIR=/tmp/stage75-evidence `
  backend python -
docker cp qcopilot-backend-1:/tmp/stage75-evidence/stage10-workflow.json `
  runtime/stage75/evidence/stage10-workflow.json
```

脚本支持 `QCOPILOT_STAGE75_EVIDENCE_DIR` 覆盖证据目录；成功标准是 `fault_buffer` 和 `slope_raster` 两个节点均为 `completed`，并且输出 Artifact 在数据库和共享制品目录中可读。

Swagger：<http://127.0.0.1:8002/docs>

## 测试与检查

```bash
ruff check .
pytest
python -m app.evals.runner
```

## 目录

`app/api` 管理路由，`app/schemas` 管理冻结的 Pydantic Schema，`app/repositories/mock.py` 提供内存数据，`app/repositories/postgres.py` 提供 PostgreSQL Agent 状态持久化，`app/services/copilot.py` 提供 SSE，`app/db` 管理 SQLAlchemy 模型，`app/agent/checkpoint.py` 管理 LangGraph Checkpoint。

## 前端 API Mode

根目录创建 `.env.local`：

```env
VITE_API_MODE=api
VITE_API_BASE_URL=http://127.0.0.1:8002/api/v1
```

前端默认使用 API 模式；只有显式设置 `VITE_API_MODE=mock` 才允许演示数据。API 模式缺少 `VITE_API_BASE_URL` 时会 fail-closed。API Mode 通过 `src/api/client.ts` 和各 Service Adapter 访问本后端，页面组件不直接调用 Axios。
依赖解析由 `uv.lock` 固定。修改 `pyproject.toml` 后必须在 `backend` 目录执行 `uv lock`，并在提交前执行 `uv lock --check`。
