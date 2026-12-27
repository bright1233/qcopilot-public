# 项目级脚本

这里放 Windows 本地启动、停止、运行检查和前端静态审计脚本。

| 脚本                         | 用途                                      |
| ---------------------------- | ----------------------------------------- |
| `start_production.ps1`       | 按生产配置启动 Backend                    |
| `start_workers.ps1`          | 启动 Celery/GIS/Report/Knowledge/MCP Worker |
| `stop_workers.ps1`           | 停止本地 Worker                           |
| `check_runtime.ps1`          | 检查 `/health`、`/ready` 和运行时诊断     |
| `check_qgis_mcp_plugin.ps1`  | 检查 QGIS/MCP 插件运行环境                |
| `audit_frontend_controls.py` | 审计前端控件与页面实现覆盖                |
| `backup_runtime.ps1`         | 按显式存储根目录创建 Artifact/数据/知识备份 |
| `restore_runtime.ps1`        | 将三个运行时备份恢复到指定目标根目录       |
| `backup_postgres.ps1`        | 创建 PostgreSQL custom-format 备份          |
| `restore_postgres.ps1`       | 在显式 `-Force` 下恢复 PostgreSQL 备份       |
| `backup_git_worktree.ps1`    | 创建 Git bundle、工作树差异和未跟踪文件归档 |
| `map_service_fixture.py`      | 提供 WMS/WMTS/XYZ/Vector Tile 本地协议夹具；`--check` 可运行六项验收 |
| `check_map_service_openlayers.mjs` | 用 OpenLayers 解析夹具 WMTS GetCapabilities，验证浏览器 TileGrid 绑定 |
| `snapshot_knowledge_contract.py` | 生成 knowledge/datasets OpenAPI 与响应契约快照 |
| `target_release_preflight.py` | 生成不含 Secret 值的 P2～P6 目标环境预检和外部阻塞证据；`--write-phase-evidence` 生成各阶段的前置条件记录 |
| `render_release_overlay.py` | 从本地兼容清单生成固定四类镜像 digest 的 release overlay，并检查不再存在可变镜像 |
| `validate_release_manifest.py` | 校验 Deployment、队列、资源、readinessProbe、immutable digest 和 SBOM/SARIF 证据一致性 |

启动脚本生成的日志统一写入 `backend/runtime/`；脚本不会替代 `backend/scripts/` 中的领域 Smoke/E2E/验收脚本。

## 发布物料门禁

先用当前镜像 digest 生成发布 overlay：

```powershell
python scripts/render_release_overlay.py `
  --output runtime/release-overlay-<date> `
  --backend-image registry.example.com/qcopilot/backend@sha256:<digest> `
  --frontend-image registry.example.com/qcopilot/frontend@sha256:<digest> `
  --report-image registry.example.com/qcopilot/report-worker@sha256:<digest> `
  --qgis-image registry.example.com/qcopilot/qgis-worker@sha256:<digest> `
  --source-revision <git-revision> `
  --config-revision <config-revision> `
  --migration-head <alembic-head>
python scripts/validate_release_manifest.py `
  --manifest-root runtime/release-overlay-<date> --strict --json
```

`QCOPILOT_SBOM_PATH` 和 `QCOPILOT_VULNERABILITY_REPORT_PATH` 必须分别指向包含镜像 digest 的 SBOM/SARIF 索引；缺少文件、digest 不一致或证据索引状态为 `BLOCKED_*` 都会让严格校验失败。Docker Scout 需要登录时，先完成登录再生成 SARIF，不得用旧镜像报告替代当前 digest 的扫描结果。
Overlay 会把源码版本、配置版本、迁移 head 和 Backend 镜像 digest 写入 `qcopilot-runtime` ConfigMap；严格校验会拒绝 `REPLACE_WITH_*`、`unknown` 等未解析值。

目标环境预检会检查 Kubernetes、数据库、中间件、共享存储、发布证据和监控规则，但不会输出 Secret 值：

```powershell
python scripts/target_release_preflight.py `
  --manifest-root runtime/release-overlay-<date> `
  --output runtime/target-release-preflight.json `
  --write-phase-evidence
```

目标环境也可以使用受保护的 `KEY=VALUE` 文件，避免手工逐项导出变量。进程环境变量优先于文件值；文件内容不会写入预检结果：

```powershell
Copy-Item deploy/target-preflight.env.example C:/secure/qcopilot/target-preflight.env
# 由发布负责人在受保护路径中替换 REPLACE_WITH_* 值
python scripts/target_release_preflight.py `
  --env-file C:/secure/qcopilot/target-preflight.env `
  --manifest-root runtime/release-overlay-<date> `
  --output runtime/target-release-preflight.json `
  --write-phase-evidence
```

退出码 `0` 表示输入和清单已满足继续执行目标验收的前置条件；退出码 `2` 表示 `BLOCKED_EXTERNAL`，退出码 `1` 表示清单结构或严格发布证据失败。`runtime/target-release-preflight.json` 只记录缺失项和状态，不记录连接串、Token 或密码。
预检会把空值以及 `REPLACE_WITH_*`、`change-me`、`<...>`、`TODO_*` 等模板占位值视为未配置，并在结果中列出对应环境变量，避免把未渲染的 Secret 示例误判为目标环境已就绪。

Knowledge Worker 的健康探针还会返回 `parser_capabilities`。原始 PDF 三轮验收要求
`raw_pdf_parser=true`，即至少安装 PyMuPDF/Docling，或配置可执行的 MinerU 运行器；只有
`mineru_prepared_output=true` 时，表示已经生成的 MinerU JSON/Markdown 可以入库，不代表
Worker 能直接处理原始 PDF。该字段应随 P4 业务验收证据保存。

## 地图服务协议验收

`npm run test:map:fixture`（或单独执行 `python scripts/map_service_fixture.py --check`）在临时端口验证 WMS
GetCapabilities/GetMap、WMTS 能力文档和瓦片、XYZ 瓦片以及 Vector Tile
响应，并用 OpenLayers 解析 WMTS 能力文档。它只验证浏览器接入协议，不代表 GeoServer/QGIS 的空间计算能力；真实
服务验收仍需把项目图层元数据指向受控的 GeoServer/WMTS/瓦片服务，并运行浏览器
验收。
