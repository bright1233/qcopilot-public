# QCopilot 部署材料

这些文件是阶段九要求的部署交付材料，不代表当前主机已经部署到 Kubernetes。

## 运行边界

- `PostgreSQL`、`RabbitMQ`、LLM 凭据和 Artifact 存储均为外置依赖。
- `REDIS_URL` 为共享限流依赖；Compose 提供独立 Redis 服务，Kubernetes 由外部 Redis Service 提供；本机生产验收使用 `qcopilot-rate-limit-redis` 映射到 `localhost:16380`。
- `backend`、GIS Worker、Report Worker、Knowledge Worker 和 MCP Worker 使用同一套应用代码与统一配置，但每个 Worker 只消费自己的队列（分别为 `gis.default`、`report.default`、`knowledge.default`、`mcp.local`）。Mission 调度已经注册到平台默认队列，不再依赖未部署的 `mission.default` 队列。这样不会因一个通用 Worker 误消费其他领域任务而破坏能力隔离。Compose 服务名为 `worker`（兼容旧启动命令）、`report-worker`、`knowledge-worker`、`mcp-worker`；Kubernetes 清单已包含 GIS、Knowledge、Report、MCP、Report Render 和 Outbox Deployment，实际集群 ready 状态仍需目标环境验收。
- `gis.qgis` 使用单独的 QGIS Worker 镜像；镜像必须由部署方提供并包含 PyQGIS/GDAL。
- Compose 现在通过 `deploy/docker/Dockerfile.qgis` 构建 QGIS Worker，默认基镜像为
  `qgis/qgis:3.40-noble`，也可用 `QCOPILOT_QGIS_BASE_IMAGE` 指定经过组织验证、且 Python
  版本不低于 3.11 的内部镜像。正式发布必须把 `QCOPILOT_QGIS_IMAGE` 固定到不可变
  digest，并先通过 `qgis_native_buffer` Worker smoke。
- `secret.example.yaml` 只包含占位符，禁止直接应用到生产集群。
- `qcopilot-artifacts` PVC 需要由集群管理员按实际存储类创建，不能用 `emptyDir` 替代；PVC 内部分为 `artifacts`、`data-assets` 和 `knowledge` 三个显式根目录。
- Docker Compose 使用三个独立宿主机目录挂载，分别由 `QCOPILOT_ARTIFACT_HOST_ROOT`、`QCOPILOT_DATA_ASSET_HOST_ROOT` 和 `QCOPILOT_KNOWLEDGE_HOST_ROOT` 覆盖。
- 本地可用 `scripts/backup_runtime.ps1` 对三个根目录分别打包；生产环境仍需由数据库/PVC/对象存储平台提供经过演练的备份与恢复策略。
- PostgreSQL 使用 `scripts/backup_postgres.ps1` 生成 custom-format 备份，使用
  `scripts/restore_postgres.ps1 -Force` 恢复；连接串建议不写内嵌密码，使用 `.pgpass`
  或平台 Secret。恢复时必须与运行时目录备份使用同一个恢复点。
- 本机或 CI 需要可重建数据库时使用 `deploy/docker/Dockerfile.postgres`，它基于
  `postgis/postgis:16-3.4` 安装 pgvector，并在初始化阶段创建 PostGIS/vector 扩展。
  现有外部数据库不被 Compose 自动替换；切换前必须先完成备份、恢复和 Alembic 验收。
- 文件制品可用 `scripts/restore_runtime.ps1` 恢复到独立目标根目录；`backup_runtime.ps1`
  会同时生成包含 SHA256 的 manifest，恢复脚本会先校验归档完整性。目标已有内容时必须
  显式传入 `-Force`。恢复后要重新执行 `/ready`、知识库检索、工作流和报告 smoke。
- Compose 的 `QCOPILOT_BACKEND_IMAGE`、`QCOPILOT_FRONTEND_IMAGE` 和 `QCOPILOT_QGIS_IMAGE` 支持传入不可变 digest；`stage9` 仅保留为兼容默认值，正式发布前必须替换。
- Kubernetes 清单中的 `stage9` 同样是镜像占位版本，部署前必须改为已扫描、已签名的版本号或 digest，并记录回滚目标。
- Worker 和 Outbox Deployment 已配置队列/数据库 readinessProbe 以及进程 livenessProbe；探针失败时 Pod 不接收流量或会被重启。
- `monitoring.yaml` 提供可导入 Prometheus 的 API、限流、Celery 和 Outbox 告警规则，并已纳入 Kustomize。Backend `/metrics` 在生产环境必须使用 Capability Token；Prometheus 推荐通过 `Authorization: Bearer <token>` 发送该 Token，不能把指标端点暴露为匿名访问。
- Kustomize 入口同时包含 `qcopilot-artifacts` 的 `ReadWriteMany` PVC、ResourceQuota、前端/Backend 入站 NetworkPolicy 和 API/前端 PDB。目标集群必须提供名为 `qcopilot-shared` 的共享 StorageClass，或在发布 overlay 中替换；不能用 `emptyDir` 代替。
- Stage4/PostGIS 的项目隔离脚本为 `deploy/sql/stage4_project_rls.sql`。执行脚本前设置 `qcopilot.stage4_schema`，并使用独立只读查询角色；应用每个查询事务都会设置 `qcopilot.project_id`。
- Kubernetes 生产配置必须设置 `STAGE4_QUERY_ROLE=qcopilot_stage4_reader`（示例见 `configmap.yaml`），并确保 Backend 连接用户有权 `SET LOCAL ROLE` 到该角色。生产启动检查会在角色缺失时保持未就绪；这样表所有者身份不会绕过 Stage4 RLS。
- 本机 Compose 默认前端入口为 `http://127.0.0.1:6000`；可通过 `QCOPILOT_FRONTEND_PORT` 覆盖宿主机端口。
  Chromium 系浏览器会将 6000 判定为 unsafe port，因此 Compose 同时提供不改变原入口的安全别名
  `http://127.0.0.1:8088`（可通过 `QCOPILOT_FRONTEND_SAFE_PORT` 覆盖）。日常浏览器验收优先使用
  8088；6000 仅在浏览器显式允许该端口时使用。两个入口指向同一个前端容器和同一个 Backend。

### Backend 端口统一与旧容器迁移

Backend 的统一内部端口为 `8000`：容器内监听 `0.0.0.0:8000`，服务发现地址固定为
`http://backend:8000`，健康检查也固定访问 `http://127.0.0.1:8000/health`。前端只通过
同源 `/api/` 反向代理访问 Backend，因此不应把 `8098` 编译进前端或业务代码。

`8098` 只允许作为迁移窗口的旧容器端口或宿主机兼容映射，不能继续作为 Compose 服务间的
DNS 端口。当前机器如果仍看到 `qcopilot-backend-1` 使用 `--port 8098`，说明容器尚未按新
Compose 重建；仅修改 compose 文件不会改变已运行容器的环境变量和启动命令。

迁移前先备份数据库和 `runtime/artifacts`、`runtime/data-assets`、
`runtime/knowledge-files` 三个目录，然后在项目根目录执行：

```powershell
$env:QCOPILOT_BACKEND_UPSTREAM = 'backend:8000'
$env:QCOPILOT_BACKEND_PORT = '8000'
docker compose -f deploy/docker/docker-compose.yml build backend frontend
docker compose -f deploy/docker/docker-compose.yml up -d --force-recreate backend frontend
docker compose -f deploy/docker/docker-compose.yml ps
docker compose -f deploy/docker/docker-compose.yml exec frontend wget -qO- http://backend:8000/health
```

确认 Backend 健康、前端 `/api/` 登录和核心接口 smoke 均通过后，再重建各类 Worker，
并从本机环境文件、脚本和 CI 中删除 `QCOPILOT_BACKEND_UPSTREAM=backend:8098`。如果仍有
宿主机程序必须访问 `localhost:8098`，可以在迁移窗口将
`QCOPILOT_BACKEND_PORT=8098`，这只会产生 `8098:8000` 的宿主机映射，服务间仍然使用
`backend:8000`；迁移完成后恢复为 `8000`。

如需在切换期间暂时连接旧 Backend，才设置
`QCOPILOT_BACKEND_UPSTREAM=backend:8098`，并且仅对旧前端容器执行；新 Backend 启动后
必须立即切回 `backend:8000`，避免双端口长期并存。

生产环境的 `VITE_API_BASE_URL` 应设置为实际 HTTPS 地址，例如
`https://qcopilot.example.com/api/v1`。

## 材料检查

发布前先执行仓库级清单检查。默认本机结果可以是
`PENDING_EXTERNAL`，它只表示尚未注入目标仓库的不可变镜像和扫描证据；不能作为生产通过。

```powershell
python scripts/validate_release_manifest.py --allow-pending-external
```

正式发布必须由流水线注入四个镜像变量（Backend、Frontend、Report Worker、QGIS Worker），
且值必须是 `@sha256:<64位摘要>`；同时提供 `QCOPILOT_SBOM_PATH` 和
`QCOPILOT_VULNERABILITY_REPORT_PATH`。严格门禁如下：

```powershell
$env:QCOPILOT_BACKEND_IMAGE = 'registry.example.com/qcopilot/backend@sha256:<digest>'
$env:QCOPILOT_FRONTEND_IMAGE = 'registry.example.com/qcopilot/frontend@sha256:<digest>'
$env:QCOPILOT_REPORT_IMAGE = 'registry.example.com/qcopilot/report-worker@sha256:<digest>'
$env:QCOPILOT_QGIS_IMAGE = 'registry.example.com/qcopilot/qgis-worker@sha256:<digest>'
$env:QCOPILOT_SBOM_PATH = 'artifacts/sbom.spdx.json'
$env:QCOPILOT_VULNERABILITY_REPORT_PATH = 'artifacts/trivy.json'
# 生成 release overlay；应用清单本身会携带不可变 digest。
python scripts/render_release_overlay.py --output runtime/release-k8s \
  --backend-image registry.example.com/qcopilot/backend@sha256:<digest> \
  --frontend-image registry.example.com/qcopilot/frontend@sha256:<digest> \
  --report-image registry.example.com/qcopilot/report-worker@sha256:<digest> \
  --qgis-image registry.example.com/qcopilot/qgis-worker@sha256:<digest> \
  --source-revision <git-revision> \
  --config-revision <config-revision> \
  --migration-head <alembic-head> \
  --force
python scripts/validate_release_manifest.py --manifest-root runtime/release-k8s --strict
```

校验器会直接读取 release overlay 中的四类不可变 digest；即使没有重复设置四个镜像环境变量，也不会把已经渲染进清单的 digest 误判为缺失。SBOM 和漏洞报告仍必须与这些 digest 一一匹配。

清单已覆盖 `knowledge.default` 与 `report.render`，与 Compose 的 Worker 队列保持一致。

```powershell
kubectl apply --dry-run=client -f deploy/k8s/configmap.yaml
kubectl apply --dry-run=client -f deploy/k8s/backend-deployment.yaml
kubectl apply --dry-run=client -f deploy/k8s/worker-deployment.yaml
kubectl apply --dry-run=client -f deploy/k8s/service.yaml
kubectl apply --dry-run=client -f deploy/k8s/ingress.yaml
kubectl apply --dry-run=client -f deploy/k8s/hpa.yaml
kubectl apply --dry-run=client -f deploy/k8s/pvc.yaml
kubectl apply --dry-run=client -f deploy/k8s/resourcequota.yaml
kubectl apply --dry-run=client -f deploy/k8s/network-policy.yaml
kubectl apply --dry-run=client -f deploy/k8s/pdb.yaml
```

推荐使用聚合入口执行验收：

```powershell
scripts\validate_k8s.ps1
kubectl kustomize deploy/k8s
```

该入口只在存在可用 `kubectl current-context` 时执行服务端 dry-run；没有集群上下文时明确返回 `NOT_DEPLOYED`，不会误把本地清单当成集群验收。

当前验收状态：

```text
K8s Manifest = READY
K8s Runtime = NOT_DEPLOYED
```

目标环境输入和 P2～P6 外部依赖可用性可用以下命令生成脱敏预检记录；命令不会输出连接串、Token 或 Secret 值：

```powershell
python scripts/target_release_preflight.py
# 同时生成 P2/P3/P5 的机器可读前置条件记录（不会冒充阶段验收）
python scripts/target_release_preflight.py --write-phase-evidence
```

不指定 `--output` 时，预检证据写入稳定路径 `runtime/target-release-preflight.json`；也可以为每个发布候选显式指定带日期的输出路径。当前候选的脱敏预检证据位于
`runtime/target-release-preflight-overlay-20261006.json`，状态为 `BLOCKED_EXTERNAL`，原因包括没有
Kubernetes current-context、目标数据库/共享存储输入、目标签名和漏洞报告证据。当前本机 SBOM 已与 overlay digest 对齐，但 Docker Scout SARIF 因认证限制记录为 `BLOCKED_AUTHENTICATION`。
同目录下的 `p2-*.json`、`p3-*.json`、`p5-*.json` 和 `p6-monitoring-preflight-*.json` 是对应阶段的前置条件记录；只有目标环境实际执行并通过各阶段步骤后，才能替换为正式验收证据。

使用当前 overlay 生成同类预检记录：

```powershell
$env:QCOPILOT_SBOM_PATH = 'runtime/release-evidence-20261006/sbom-index.json'
$env:QCOPILOT_VULNERABILITY_REPORT_PATH = 'runtime/release-evidence-20261006/vulnerability-index.json'
python scripts/target_release_preflight.py `
  --manifest-root runtime/release-overlay-20261006 `
  --output runtime/target-release-preflight-overlay-20261006.json `
  --write-phase-evidence
```

目标环境正式执行时，将 `deploy/target-preflight.env.example` 复制到受保护路径，替换全部
`REPLACE_WITH_*` 值，再通过 `--env-file` 运行预检。环境变量优先于文件内容，预检结果只记录
缺失变量名和状态，不记录连接串或 Token：

```powershell
python scripts/target_release_preflight.py `
  --env-file C:/secure/qcopilot/target-preflight.env `
  --manifest-root /secure/qcopilot/release-overlay `
  --output runtime/target-release-preflight.json `
  --write-phase-evidence
```

## Linux Compose 验收顺序

```bash
export QCOPILOT_ENV_FILE=/secure/qcopilot/.env.production
export QCOPILOT_BACKEND_IMAGE=qcopilot/backend@sha256:<digest>
export QCOPILOT_FRONTEND_IMAGE=qcopilot/frontend@sha256:<digest>
export QCOPILOT_QGIS_BASE_IMAGE=registry.example.com/qgis-python:3.40-py311
export QCOPILOT_QGIS_IMAGE=qcopilot/qgis-worker@sha256:<digest>
docker compose -f deploy/docker/docker-compose.yml build
docker compose -f deploy/docker/docker-compose.yml up -d
docker compose -f deploy/docker/docker-compose.yml ps
curl --fail http://127.0.0.1:8000/ready
```

验收时依次执行数据库迁移、Provider smoke、RAG 重建/检索、备份、清空后的恢复，
再执行隔离用户的三轮栅格和三轮矢量真实浏览器/GIS 测试。任一恢复或连续运行失败，
保留 `PARTIAL` 状态并修复后重新开始三轮计数。

隔离账号示例：

```powershell
cd D:\QCopilot\backend
$env:E2E_ADMIN_PASSWORD = '<secret-from-secret-manager>'
D:\aconda\python.exe scripts\prepare_real_e2e.py prepare
$env:E2E_IDENTIFIER = 'e2e-real-user'
$env:E2E_REAL_EXECUTION = '1'
$env:E2E_REAL_EXECUTION_ROUNDS = '3'
$env:E2E_BASE_URL = 'https://qcopilot-acceptance.example.com'
cd D:\QCopilot
npm run test:e2e -- e2e/real-workflow-execution.spec.ts --workers=1
```

验收结束后执行 `scripts\prepare_real_e2e.py clean`，并删除测试项目产生的临时制品。
