from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.agent.checkpoint import CheckpointFactory
from app.agent.planner.task_planner import TaskPlanner
from app.agent.router.intent_router import IntentRouter
from app.agent.title import ConversationTitleGenerator
from app.core.config import Settings
from app.data_query.guard import SQLGuard
from app.data_query.planner import DataQueryPlanner
from app.db.session import build_engine
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.platform.jobs.celery_app import create_celery_app
from app.rag.embedding.gateway import EmbeddingConfig
from app.rag.rerank.gateway import RerankConfig
from app.reporting.api_service import ReportAgentService
from app.reporting.events import PostgresReportEventRepository
from app.reporting.runtime import PostgresReportRuntimeRepository
from app.repositories.factory import get_governance_repository, get_repository
from app.repositories.governance import GovernanceRepository
from app.repositories.postgres import PostgresRepository

MIGRATED_MODULES = (
    "app/agent/planner/task_planner.py",
    "app/agent/router/intent_router.py",
    "app/agent/title.py",
    "app/agent/team_dispatcher.py",
    "app/agent/orchestrator.py",
    "app/data_query/catalog.py",
    "app/data_query/engine.py",
    "app/data_query/executor.py",
    "app/data_query/guard.py",
    "app/data_query/planner.py",
    "app/data_query/region_catalog.py",
    "app/rag/embedding/gateway.py",
    "app/rag/rerank/gateway.py",
    "app/rag/engine.py",
    "app/rag/ingestion/pipeline.py",
    "app/llm/gateway.py",
    "app/llm/router.py",
    "app/llm/providers/deepseek.py",
    "app/llm/providers/qwen.py",
    "app/agent/checkpoint.py",
    "app/memory/service.py",
    "app/platform/jobs/celery_app.py",
    "app/platform/outbox/runner.py",
    "app/platform/runs/reconciler.py",
    "app/platform/runs/celery_tasks.py",
    "app/db/session.py",
    "app/repositories/factory.py",
    "app/repositories/governance.py",
    "app/repositories/postgres.py",
    "app/reporting/api_service.py",
    "app/reporting/events.py",
    "app/reporting/runtime.py",
    "app/reporting/planner.py",
    "app/reporting/pdf_service.py",
    "app/rag/ingestion/celery_tasks.py",
    "app/services/storage_summary.py",
    "app/services/data_asset_storage.py",
    "app/mcp/registry.py",
    "app/mcp/credential_metadata.py",
    "app/mcp/connection.py",
    "app/mcp/resource.py",
    "app/mcp/execution.py",
    "app/mcp/gateway.py",
    "app/mcp/celery_tasks.py",
    "app/workflow/persistence.py",
    "app/workflow/lease.py",
    "app/workflow/planning.py",
    "app/workflow/service.py",
    "app/workflow/execution.py",
    "app/workflow/diagnostics.py",
    "app/workflow/project_inputs.py",
    "app/workflow/celery_tasks.py",
    "app/workflow/qgis_tasks.py",
    "app/mission/worker.py",
    "app/mission/specialized.py",
    "app/mission/celery_tasks.py",
    "app/reporting/resolvers.py",
    "app/reporting/rendering_service.py",
    "app/reporting/celery_tasks.py",
    "app/core/auth.py",
    "app/core/security.py",
    "app/api/router.py",
    "app/algorithm/catalog.py",
    "app/tools/registry.py",
    "app/tools/real/chat.py",
    "app/tools/real/workflow.py",
    "app/agent/graph.py",
    "app/api/v1/auth.py",
    "app/api/v1/reports.py",
    "app/api/v1/agent.py",
    "app/api/v1/data.py",
    "app/api/v1/algorithms.py",
    "app/api/v1/data_sources.py",
    "app/api/v1/layers.py",
)


def test_first_settings_batch_does_not_import_module_singleton() -> None:
    root = Path(__file__).parents[1] / "app"
    for relative in MIGRATED_MODULES:
        tree = ast.parse((root / relative.removeprefix("app/")).read_text(encoding="utf-8"))
        imports = [
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            and node.module == "app.core.config"
            for alias in node.names
        ]
        assert "settings" not in imports, relative


def test_query_and_agent_components_accept_isolated_settings() -> None:
    isolated = Settings(
        _env_file=None,
        app_name="isolated-settings-test",
        data_query_default_limit=17,
        data_query_max_limit=23,
        chat_provider="isolated-chat",
    )

    planner = DataQueryPlanner(settings=isolated)
    guard = SQLGuard(settings=isolated)
    task_planner = TaskPlanner(settings=isolated)
    intent_router = IntentRouter(settings=isolated)

    assert planner.settings is isolated
    assert planner.settings.data_query_default_limit == 17
    assert planner.settings.data_query_max_limit == 23
    assert guard.settings is isolated
    assert task_planner.settings is isolated
    assert intent_router.settings is isolated


def test_title_generator_uses_injected_provider() -> None:
    isolated = Settings(_env_file=None, chat_provider="isolated-chat")
    generator = ConversationTitleGenerator(object(), settings=isolated)

    assert generator.settings is isolated
    assert generator.settings.chat_provider == "isolated-chat"


def test_rag_provider_configs_use_injected_settings() -> None:
    isolated = Settings(
        _env_file=None,
        embedding_provider="qwen",
        qwen_embedding_model="isolated-embedding",
        embedding_dimension=1024,
        rerank_provider="qwen",
        qwen_rerank_model="isolated-rerank",
        rerank_top_n=3,
    )

    embedding = EmbeddingConfig.from_settings(isolated)
    rerank = RerankConfig.from_settings(isolated)

    assert embedding.model == "isolated-embedding"
    assert embedding.dimension == 1024
    assert rerank.model == "isolated-rerank"
    assert rerank.top_n == 3


def test_llm_gateway_and_router_use_injected_settings() -> None:
    isolated = Settings(
        _env_file=None,
        llm_mode="mock",
        llm_max_retries=2,
        llm_timeout_seconds=7.0,
        llm_router_timeout_seconds=2.0,
    )

    gateway = LLMGateway(settings=isolated, providers={"mock": MockLLMProvider()})

    assert gateway.settings is isolated
    assert gateway.model_router.config is isolated
    assert gateway._request_timeout("router") == 2.0


def test_checkpoint_factory_uses_injected_settings() -> None:
    isolated = Settings(_env_file=None, langgraph_checkpointer="memory")

    factory = CheckpointFactory(settings=isolated)

    assert factory.settings is isolated
    assert factory.mode == "memory"


def test_celery_app_uses_injected_settings() -> None:
    isolated = Settings(
        _env_file=None,
        celery_broker_url="memory://",
        celery_default_queue="isolated.default",
        celery_qgis_queue="isolated.qgis",
    )

    app = create_celery_app(isolated)

    assert app.conf.get("broker_url") == "memory://"
    assert app.conf.task_default_queue == "isolated.default"
    assert app.conf.task_routes["qcopilot.workflow.qgis"]["queue"] == "isolated.qgis"


def test_repository_and_engine_boundaries_use_injected_settings() -> None:
    isolated = Settings(
        _env_file=None,
        repository="memory",
        database_url="postgresql+psycopg://user:pass@localhost:5432/app",
        stage4_database_url="postgresql+psycopg://user:pass@localhost:5432/stage4",
    )

    engine = build_engine(isolated.database_url, settings=isolated)
    postgres = PostgresRepository(settings=isolated)
    governance = GovernanceRepository(settings=isolated)

    assert engine.url.render_as_string(hide_password=True).endswith("/app")
    assert postgres.settings is isolated
    assert governance.settings is isolated
    assert get_repository(isolated) is get_governance_repository(isolated)


def test_report_runtime_boundaries_use_injected_settings() -> None:
    isolated = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:pass@localhost:5432/app",
        stage4_database_url="postgresql+psycopg://user:pass@localhost:5432/stage4",
        report_database_url="postgresql+psycopg://user:pass@localhost:5432/report",
    )

    runtime_repository = PostgresReportRuntimeRepository(settings=isolated)
    event_repository = PostgresReportEventRepository(settings=isolated)
    service = ReportAgentService(settings=isolated)

    assert runtime_repository.settings is isolated
    assert event_repository.settings is isolated
    assert service.settings is isolated
    assert service.database_url == isolated.report_database_url


def test_platform_recovery_boundaries_use_injected_settings() -> None:
    from app.platform.outbox.runner import build_dispatcher
    from app.platform.runs.reconciler import RunReconciler

    isolated = Settings(
        _env_file=None,
        database_url="sqlite+pysqlite:///:memory:",
        celery_broker_url="memory://",
        celery_default_queue="isolated.default",
        celery_qgis_queue="isolated.qgis",
        workflow_run_timeout_seconds=91,
        task_run_timeout_seconds=92,
    )

    reconciler = RunReconciler(settings=isolated)
    dispatcher = build_dispatcher(settings=isolated)

    assert reconciler.settings is isolated
    assert dispatcher.job_client.config.broker_url == "memory://"
    assert dispatcher.job_client.config.default_queue == "isolated.default"
    assert dispatcher.job_client.config.qgis_queue == "isolated.qgis"


def test_report_planning_and_pdf_use_injected_settings() -> None:
    from app.reporting.pdf_service import LibreOfficeHeadlessAdapter, PDFConversionService
    from app.reporting.planner import ReportPlanner

    isolated = Settings(
        _env_file=None,
        report_pdf_enabled=True,
        libreoffice_executable="isolated-soffice",
        pdf_conversion_timeout_seconds=41,
    )
    planner = ReportPlanner(settings=isolated)
    adapter = LibreOfficeHeadlessAdapter(settings=isolated)
    service = PDFConversionService(settings=isolated)

    assert planner.settings is isolated
    assert adapter.settings is isolated
    assert adapter.timeout_seconds == 41
    assert service.settings is isolated
    assert service.adapter.settings is isolated


def test_knowledge_worker_factories_use_injected_settings() -> None:
    from app.rag.ingestion import celery_tasks

    isolated = Settings(
        _env_file=None,
        database_url="sqlite+pysqlite:///:memory:",
        stage4_database_url="sqlite+pysqlite:///:memory:",
        celery_knowledge_queue="isolated.knowledge",
    )

    engine = celery_tasks._engine(isolated)
    storage = celery_tasks._storage(isolated)

    assert engine.url.drivername == "sqlite+pysqlite"
    assert storage is not None


def test_storage_services_use_injected_settings(tmp_path) -> None:
    from app.services.data_asset_storage import DataAssetStorage
    from app.services.storage_summary import StorageSummaryService

    isolated = Settings(
        _env_file=None,
        stage4_database_url="sqlite+pysqlite:///:memory:",
        data_asset_max_file_size_bytes=17,
        storage_capacity_bytes=100,
        workflow_artifact_root=str(tmp_path),
    )
    storage = DataAssetStorage(tmp_path / "assets", settings=isolated)
    summary = StorageSummaryService(settings=isolated)

    assert storage.settings is isolated
    assert summary.settings is isolated


def test_mcp_registry_and_credential_metadata_use_injected_settings() -> None:
    from app.mcp.credential_metadata import CredentialMetadataService
    from app.mcp.registry import MCPServerRegistry, _session_factory, get_mcp_registry

    isolated = Settings(
        _env_file=None,
        database_url="sqlite+pysqlite:///:memory:",
        report_database_url="",
        stage4_database_url="sqlite+pysqlite:///:memory:",
        database_connect_timeout=13,
    )
    registry = MCPServerRegistry(settings=isolated)
    metadata = CredentialMetadataService(settings=isolated)
    factory = _session_factory(settings=isolated)
    isolated_registry = get_mcp_registry(isolated)

    assert registry.settings is isolated
    assert metadata.settings is isolated
    assert factory.kw.get("bind") is not None
    assert isolated_registry.settings is isolated


def test_mcp_connection_and_resource_boundaries_use_injected_settings(tmp_path) -> None:
    from app.mcp.connection import MCPConnectionManager
    from app.mcp.resource import MCPResourceService

    isolated = Settings(
        _env_file=None,
        database_url="sqlite+pysqlite:///:memory:",
        report_database_url="",
        stage4_database_url="sqlite+pysqlite:///:memory:",
        mcp_http_enabled=False,
        mcp_stdio_enabled=False,
        mcp_resource_max_bytes=23,
        workflow_artifact_root=str(tmp_path),
    )
    manager = MCPConnectionManager(settings=isolated)
    service = MCPResourceService(manager=manager, settings=isolated)

    assert manager.settings is isolated
    assert service.settings is isolated
    assert service.manager is manager


def test_mcp_execution_and_gateway_boundaries_use_injected_settings(tmp_path) -> None:
    from app.mcp.execution import MCPExecutionService
    from app.mcp.gateway import MCPGateway

    isolated = Settings(
        _env_file=None,
        database_url="sqlite+pysqlite:///:memory:",
        report_database_url="",
        stage4_database_url="sqlite+pysqlite:///:memory:",
        mcp_retry_max_attempts=3,
        mcp_retry_delay_seconds=0.1,
        workflow_artifact_root=str(tmp_path),
    )
    execution = MCPExecutionService(settings=isolated)
    gateway = MCPGateway(settings=isolated)

    assert execution.settings is isolated
    assert gateway.settings is isolated
    assert execution.manager.settings is isolated
    assert gateway.manager.settings is isolated


def test_workflow_boundaries_use_injected_settings(tmp_path) -> None:
    from app.workflow.lease import WorkflowLeaseHeartbeat
    from app.workflow.persistence import WorkflowPersistence
    from app.workflow.service import WorkflowService

    isolated = Settings(
        _env_file=None,
        database_url="sqlite+pysqlite:///:memory:",
        workflow_artifact_root=str(tmp_path),
        workflow_run_timeout_seconds=123,
        run_lease_seconds=99,
    )
    persistence = WorkflowPersistence(isolated.database_url, settings=isolated)
    service = WorkflowService(settings=isolated, persistence=persistence)
    heartbeat = WorkflowLeaseHeartbeat(object(), "run-test", settings=isolated)

    assert persistence.settings is isolated
    assert service.settings is isolated
    assert service.planner.settings is isolated
    assert heartbeat.settings is isolated

    from app.workflow.project_inputs import ProjectLayerInputResolver

    resolver = ProjectLayerInputResolver(settings=isolated, asset_root=tmp_path)
    assert resolver.settings is isolated
    assert resolver.asset_root == tmp_path


def test_mission_boundaries_use_injected_settings(tmp_path) -> None:
    from app.mission.agents import AgentRegistry
    from app.mission.specialized import DataAgent
    from app.mission.worker import MissionWorker
    from app.tools.executor import ToolExecutor
    from app.tools.registry import ToolRegistry

    isolated = Settings(
        _env_file=None,
        database_url="sqlite+pysqlite:///:memory:",
        report_database_url="sqlite+pysqlite:///:memory:",
        workflow_artifact_root=str(tmp_path),
        celery_mission_queue="isolated.mission",
    )
    worker = MissionWorker(app=object(), settings=isolated)
    registry = ToolRegistry()
    agent = DataAgent(registry, AgentRegistry.default(), ToolExecutor(registry), settings=isolated)

    assert worker.settings is isolated
    assert agent.settings is isolated


def test_report_resolvers_use_injected_settings(tmp_path) -> None:
    from app.reporting.resolvers import ProjectContextResolver, WorkflowArtifactResolver

    isolated = Settings(
        _env_file=None,
        database_url="sqlite+pysqlite:///:memory:",
        workflow_artifact_root=str(tmp_path),
    )
    context = ProjectContextResolver(settings=isolated)
    artifacts = WorkflowArtifactResolver(settings=isolated)

    assert context.settings is isolated
    assert artifacts.settings is isolated
    assert artifacts.artifact_store.root == tmp_path


def test_auth_token_boundaries_use_injected_settings() -> None:
    from app.core.auth import decode_access_token, issue_access_token, refresh_expiry

    isolated = Settings(
        _env_file=None,
        auth_secret="isolated-auth-secret",
        auth_access_ttl_seconds=17,
        auth_refresh_ttl_days=3,
    )
    token = issue_access_token("user-1", "session-1", settings=isolated)
    payload = decode_access_token(token, settings=isolated)

    assert payload is not None
    assert payload["sub"] == "user-1"
    assert refresh_expiry(settings=isolated) > datetime.now(UTC) + timedelta(days=2)


def test_tool_algorithm_and_graph_boundaries_use_injected_settings() -> None:
    from app.algorithm.catalog import AlgorithmCatalog
    from app.tools.registry import build_default_registry

    isolated = Settings(
        _env_file=None,
        repository="memory",
        runtime_profile="development",
        mcp_enabled=False,
        agent_max_iterations=7,
    )
    catalog = AlgorithmCatalog(settings=isolated)
    registry = build_default_registry(include_demo_tools=False, settings=isolated)

    assert catalog.settings is isolated
    assert registry.list_ids()
