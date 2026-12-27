# QCopilot 运行时版本基线

本文件是镜像、队列 Worker 和本机验收的版本记录。生产发布时应将 `stage9` 替换为不可变镜像 tag 或 digest，并在发布记录中保存对应 digest。

| 组件 | 当前基线 |
| --- | --- |
| Backend/Worker Python | 3.12 slim |
| FastAPI | 0.141.1（由 `backend/uv.lock` 锁定） |
| LangChain / LangGraph | 1.4.2 / 1.2.11 |
| Celery / Redis 客户端 | 5.6.3 / 6.4.0 |
| PostgreSQL/PostGIS | PostgreSQL 16 / PostGIS 3.4（Compose 镜像基线） |
| Redis | 7-alpine |
| RabbitMQ | 外部依赖，由 `RABBITMQ_URL` 注入；发布记录必须补充服务端版本 |
| LibreOffice | report Worker 镜像内 `libreoffice-writer`，通过 `soffice --headless` 探针确认 |
| QGIS | 3.40.15-Bratislava，独立 `gis.qgis` Worker |
| Frontend 构建 | Node 22；运行时 nginx 1.27-alpine |

发布门禁必须同时记录：镜像 digest、Alembic head、前端构建 commit、Worker 队列能力快照和 `/ready` 响应。
