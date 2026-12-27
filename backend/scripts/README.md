# 后端场景与验收脚本

后端脚本按用途分组，脚本生成的证据默认写入 `runtime/`，运行前要确认环境变量和数据库指向的是开发/验收环境。

| 前缀/脚本                                     | 用途                                             |
| --------------------------------------------- | ------------------------------------------------ |
| `seed_*`、`import_*`、`prepare_*`、`ingest_*` | 场景、模板、知识库和数据初始化                   |
| `run_*`                                       | 洪雅/招远业务闭环运行                            |
| `stage65_*`、`stage7*`                        | GIS、Report 和运行时专项 Smoke/E2E               |
| `stage8*`、`stage85_*`                        | MCP Gateway、恢复、取消、并发和安全验收          |
| `stage9_*`                                    | Mission 编排、恢复、并发、工作流规划和审计验收   |
| `stage95_*`                                   | Capability/Readiness、服务级恢复、最终回归和封版 |
| `bootstrap_admin.py`                          | 初始化本地管理员账号                             |
| `prepare_real_e2e.py`                         | 准备或清理隔离真实浏览器 E2E 用户与项目成员关系 |
| `provider_smoke.py`                           | LLM Provider 连通性 Smoke                        |
| `qwen_rag_provider_smoke.py`                  | Qwen Embedding/Rerank 真实 Provider Smoke        |
| `reindex_knowledge_embeddings.py`             | 可恢复重建 RAG 的 1024 维 `embedding_v2`         |

`stage9_workflow_planning_probe.py` 默认从当前 Windows 用户的凭据管理器读取
`QCopilot.Stage9Probe/admin`；也可用 `QCOPILOT_TEST_ADMIN_PASSWORD` 临时覆盖，或在
Git 忽略的 `backend/.env.local` 中配置并通过 `--env-file` 加载。不要把管理员密码写入
`backend/.env.production`。脚本只验证受保护的规划与审计读取链路，不保存工作流版本、不执行 GIS 工具。

`stage1_workflow_planning_regression.py` 是阶段 1 的固定 HTTP 回归矩阵：先验证无匹配时
生成 DAG，再发布临时版本验证优先复用，最后验证缺少图层时保持复用来源并返回
`needs_input`。临时工作流会在脚本结束时归档；脚本仍使用同一套本地凭据加载约定。

`stage2_workflow_handoff_probe.py` 验证规划审计 ID 经由真实 API 进入工作流草稿，草稿
自动保存递增 revision，并在保存的工作流版本 metadata 中保留该 ID；临时保存版本会归档。

`stage3_planned_gis_probe.py` 验证自然语言规划的生成路径和发布后复用路径，随后把两种
规划结果提交给真实 Celery GIS Worker，轮询运行状态并检查节点完成、输出图层和栅格/矢量
链路。该脚本会使用带时间戳的目标和临时发布夹具，结束时归档夹具；它不替代真实浏览器
地图验收。

`stage3_vector_gis_probe.py` 针对标准矢量链“断层缓冲 2 km → 与 Au 异常相交”执行同样
的生成、发布复用和三轮 Worker 回归；首轮使用保存/发布版本，后续使用规划复用副本。

阶段 2/3 探针支持 `--identifier` 和 `--password-env`。目标环境验收应先用
`prepare_real_e2e.py prepare` 创建隔离用户，再设置 `E2E_IDENTIFIER`、
`E2E_ADMIN_PASSWORD`，并把 `E2E_PASSWORD_ENV=E2E_ADMIN_PASSWORD` 传给探针；默认的
`admin` 仅用于本机联调，不作为目标环境证据。

`stage7_5_rag_probe.py` 支持 `--env-file`，默认加载 `backend/.env.production`，确保
探针在导入应用模块前读取 Qwen 配置。使用 `--env-file .env.production` 时，输出中的
Provider、向量维度和检索结果才可作为真实 Provider 证据。

`stage7_5_report_e2e.py` 同样默认读取 `backend/.env.production`，也可通过
`QCOPILOT_STAGE75_ENV_FILE` 指定验收配置；报告制品根目录可用
`QCOPILOT_ARTIFACT_ROOT` 覆盖。报告验收必须与 RAG 探针使用同一个数据库和制品恢复点。

`stage4_five_mode_probe.py` 在真实运行时验证五种显式对话模式的事件契约：智能问答、智能问数、
知识库问答完成；工作流规划停在确认门；报告模式返回可解释的依赖结果。Windows PostgreSQL
运行时需要 SelectorEventLoop，脚本会自动设置；生产配置用 `--env-file .env.production`。
它不代替阶段 4 的真实 RAG/Report 跨源探针，后者使用 `stage7_5_rag_probe.py` 和
`stage7_5_report_e2e.py`。

通用测试入口仍然是 `pytest -q`；不要用单个阶段脚本的结果代替完整回归。

## 本机 Stage 9/9.5 复验

以下命令使用本机 Compose 对外暴露的 Backend `8000` 和本地验收库；目标环境执行时
只需替换 API、数据库和凭据变量，不要把本机地址写入发布配置：

```powershell
$env:QCOPILOT_STAGE95_API = "http://127.0.0.1:8000"
$env:DATABASE_URL = "postgresql+psycopg://qcopilot:qcopilot@localhost:5432/qcopilot"
python scripts/stage95_runtime_audit.py
python scripts/stage9_evaluation.py
python scripts/stage9_recovery_evaluation.py
```

三个脚本分别验证运行时 readiness、Mission 编排与权限契约、PostgreSQL 持久化恢复。
证据写入仓库根目录的 `runtime/stage95/evidence/` 和 `runtime/stage9/evidence/`；目标环境
仍需补充多副本故障注入、镜像回滚和 RTO/RPO 记录。
