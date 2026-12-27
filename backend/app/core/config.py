from __future__ import annotations

import logging
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "QCopilot"
    build_revision: str = Field(default="workspace", validation_alias="QCOPILOT_BUILD_REVISION")
    source_revision: str = Field(default="workspace", validation_alias="QCOPILOT_SOURCE_REVISION")
    config_revision: str = Field(
        default="unversioned", validation_alias="QCOPILOT_CONFIG_REVISION"
    )
    migration_head: str = Field(default="unknown", validation_alias="QCOPILOT_MIGRATION_HEAD")
    image_digest: str = Field(default="unknown", validation_alias="QCOPILOT_IMAGE_DIGEST")
    route_policy_version: str = Field(
        default="route-policy-v1", validation_alias="QCOPILOT_ROUTE_POLICY_VERSION"
    )
    query_strategy_version: str = Field(
        default="query-strategy-v1", validation_alias="QCOPILOT_QUERY_STRATEGY_VERSION"
    )
    app_env: str = "development"
    runtime_profile: str = Field(
        default="development", validation_alias="QCOPILOT_RUNTIME_PROFILE"
    )
    agent_runtime: Literal["legacy", "langchain"] = Field(
        default="legacy", validation_alias="QCOPILOT_AGENT_RUNTIME"
    )
    agent_rollout_percentage: int = Field(
        default=0, ge=0, le=100, validation_alias="QCOPILOT_AGENT_ROLLOUT_PERCENTAGE"
    )
    report_agent_team_enabled: bool = Field(
        default=False, validation_alias="QCOPILOT_REPORT_AGENT_TEAM_ENABLED"
    )
    report_agent_team_rollout_percentage: int = Field(
        default=0,
        ge=0,
        le=100,
        validation_alias="QCOPILOT_REPORT_AGENT_TEAM_ROLLOUT_PERCENTAGE",
    )
    report_section_concurrency: int = Field(
        default=2,
        ge=1,
        le=8,
        validation_alias="QCOPILOT_REPORT_SECTION_CONCURRENCY",
    )
    debug: bool = True
    api_prefix: str = "/api/v1"
    database_url: str = "postgresql+psycopg://qcopilot:qcopilot@localhost:5432/qcopilot"
    stage4_database_url: str = Field(
        default="postgresql+psycopg://postgres@localhost:5432/postgres",
        validation_alias="STAGE4_DATABASE_URL",
    )
    report_database_url: str = Field(
        default="",
        validation_alias="REPORT_DATABASE_URL",
    )
    stage4_schema_name: str = Field(
        default="qcopilot_stage4",
        validation_alias="STAGE4_SCHEMA_NAME",
    )
    stage4_query_role: str = Field(default="", validation_alias="STAGE4_QUERY_ROLE")
    database_connect_timeout: int = 5
    data_query_default_limit: int = Field(default=200, validation_alias="DATA_QUERY_DEFAULT_LIMIT")
    data_query_max_limit: int = Field(default=2000, validation_alias="DATA_QUERY_MAX_LIMIT")
    data_query_sensitive_columns: list[str] = Field(
        default_factory=list,
        validation_alias="DATA_QUERY_SENSITIVE_COLUMNS",
    )
    query_max_plan_cost: float = Field(default=100000.0, validation_alias="QUERY_MAX_PLAN_COST")
    query_max_estimated_rows: int = Field(
        default=100000, validation_alias="QUERY_MAX_ESTIMATED_ROWS"
    )
    query_statement_timeout_ms: int = Field(
        default=15000, validation_alias="QUERY_STATEMENT_TIMEOUT_MS"
    )
    embedding_provider: str = Field(default="mock", validation_alias="QCOPILOT_EMBEDDING_PROVIDER")
    embedding_model: str = Field(
        default="mock-geology-v1", validation_alias="QCOPILOT_EMBEDDING_MODEL"
    )
    embedding_dimension: int = Field(default=128, validation_alias="QCOPILOT_EMBEDDING_DIMENSION")
    embedding_version: str = Field(default="v1", validation_alias="QCOPILOT_EMBEDDING_VERSION")
    embedding_storage_column: str = Field(
        default="embedding", validation_alias="QCOPILOT_EMBEDDING_STORAGE_COLUMN"
    )
    embedding_batch_size: int = Field(
        default=10, validation_alias="QCOPILOT_EMBEDDING_BATCH_SIZE"
    )
    embedding_max_retries: int = Field(
        default=2, validation_alias="EMBEDDING_MAX_RETRIES"
    )
    embedding_retry_delay_seconds: float = Field(
        default=1.0, validation_alias="EMBEDDING_RETRY_DELAY_SECONDS"
    )
    qwen_embedding_base_url: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
        validation_alias="QWEN_EMBEDDING_BASE_URL",
    )
    qwen_embedding_model: str = Field(
        default="text-embedding-v4", validation_alias="QWEN_EMBEDDING_MODEL"
    )
    embedding_timeout_seconds: float = Field(
        default=30.0, validation_alias="EMBEDDING_TIMEOUT_SECONDS"
    )
    rerank_provider: str = Field(default="mock", validation_alias="QCOPILOT_RERANK_PROVIDER")
    rerank_model: str = Field(
        default="mock-geology-rerank-v1", validation_alias="QCOPILOT_RERANK_MODEL"
    )
    qwen_rerank_base_url: str = Field(
        default="",
        validation_alias="QWEN_RERANK_BASE_URL",
    )
    qwen_rerank_model: str = Field(default="qwen3-rerank", validation_alias="QWEN_RERANK_MODEL")
    rerank_top_n: int = Field(default=8, validation_alias="QCOPILOT_RERANK_TOP_N")
    rerank_instruct: str = Field(
        default="Retrieve factual passages that answer the geoscience question.",
        validation_alias="QCOPILOT_RERANK_INSTRUCT",
    )
    rerank_max_retries: int = Field(default=2, validation_alias="RERANK_MAX_RETRIES")
    rerank_retry_delay_seconds: float = Field(
        default=1.0, validation_alias="RERANK_RETRY_DELAY_SECONDS"
    )
    rerank_timeout_seconds: float = Field(default=30.0, validation_alias="RERANK_TIMEOUT_SECONDS")
    redis_url: str = "redis://localhost:6379/0"
    frontend_origin: str = "http://127.0.0.1:5177"
    frontend_origins: str = Field(default="", validation_alias="FRONTEND_ORIGINS")
    repository: str = Field(default="memory", validation_alias="QCOPILOT_REPOSITORY")
    workflow_persistence: str = Field(
        default="memory", validation_alias="QCOPILOT_WORKFLOW_PERSISTENCE"
    )
    workflow_executor: str = Field(default="local", validation_alias="QCOPILOT_WORKFLOW_EXECUTOR")
    # The lease must exceed the longest bounded Agent call.  With a 180s
    # Agent deadline, a 120s lease allowed the reconciler to time out a task
    # while its model/tool call was still inside the supported budget.
    run_lease_seconds: int = Field(default=300, validation_alias="QCOPILOT_RUN_LEASE_SECONDS")
    run_reconcile_interval_seconds: int = Field(
        default=60, validation_alias="QCOPILOT_RUN_RECONCILE_INTERVAL_SECONDS"
    )
    workflow_run_timeout_seconds: int = Field(
        default=3600, validation_alias="QCOPILOT_WORKFLOW_RUN_TIMEOUT_SECONDS"
    )
    task_run_timeout_seconds: int = Field(
        default=1800, validation_alias="QCOPILOT_TASK_RUN_TIMEOUT_SECONDS"
    )
    confirmation_ttl_seconds: int = Field(
        default=86400, validation_alias="QCOPILOT_CONFIRMATION_TTL_SECONDS"
    )
    outbox_enabled: bool = Field(default=False, validation_alias="QCOPILOT_OUTBOX_ENABLED")
    celery_broker_url: str = Field(
        default="amqp://guest:guest@localhost:5672//", validation_alias="CELERY_BROKER_URL"
    )
    celery_default_queue: str = Field(
        default="gis.default", validation_alias="CELERY_DEFAULT_QUEUE"
    )
    celery_qgis_queue: str = Field(default="gis.qgis", validation_alias="CELERY_QGIS_QUEUE")
    celery_report_queue: str = Field(
        default="report.default", validation_alias="CELERY_REPORT_QUEUE"
    )
    celery_report_render_queue: str = Field(
        default="report.render", validation_alias="CELERY_REPORT_RENDER_QUEUE"
    )
    celery_mcp_queue: str = Field(default="mcp.local", validation_alias="CELERY_MCP_QUEUE")
    celery_knowledge_queue: str = Field(
        default="knowledge.default", validation_alias="CELERY_KNOWLEDGE_QUEUE"
    )
    # Deprecated compatibility setting. Mission scheduling now uses the
    # platform default queue; keep this readable during migration of old envs.
    celery_mission_queue: str = Field(
        default="gis.default", validation_alias="CELERY_MISSION_QUEUE"
    )
    celery_task_module: str = Field(
        default="app.workflow.celery_tasks", validation_alias="QCOPILOT_CELERY_TASK_MODULE"
    )
    workflow_artifact_root: str = Field(default="", validation_alias="QCOPILOT_ARTIFACT_ROOT")
    data_asset_root: str = Field(default="", validation_alias="QCOPILOT_DATA_ASSET_ROOT")
    qgis_process_executable: str = Field(
        default="", validation_alias="QCOPILOT_QGIS_PROCESS_EXECUTABLE"
    )
    data_asset_max_file_size_bytes: int = Field(
        default=100 * 1024 * 1024, validation_alias="QCOPILOT_DATA_ASSET_MAX_FILE_SIZE_BYTES"
    )
    knowledge_storage_root: str = Field(
        default="", validation_alias="QCOPILOT_KNOWLEDGE_STORAGE_ROOT"
    )
    storage_capacity_bytes: int | None = Field(
        default=None, validation_alias="QCOPILOT_STORAGE_CAPACITY_BYTES"
    )
    # PDF export is intentionally opt-in. Report generation currently
    # delivers the validated DOCX artifact.
    report_pdf_enabled: bool = Field(default=False, validation_alias="QCOPILOT_REPORT_PDF_ENABLED")
    pdf_backend: str = Field(default="libreoffice", validation_alias="QCOPILOT_PDF_BACKEND")
    libreoffice_executable: str = Field(default="", validation_alias="LIBREOFFICE_EXECUTABLE")
    pdf_conversion_timeout_seconds: int = Field(
        default=180, validation_alias="PDF_CONVERSION_TIMEOUT_SECONDS"
    )
    llm_mode: str = Field(default="hybrid", validation_alias="QCOPILOT_LLM_MODE")
    langgraph_checkpointer: str = Field(default="memory", validation_alias="LANGGRAPH_CHECKPOINTER")

    # Agent memory is opt-in.  Read and write paths are separate so a new
    # release can shadow or audit memory safely before it changes prompts.
    memory_read_enabled: bool = Field(
        default=False, validation_alias="QCOPILOT_MEMORY_READ_ENABLED"
    )
    memory_candidate_enabled: bool = Field(
        default=False, validation_alias="QCOPILOT_MEMORY_CANDIDATE_ENABLED"
    )
    memory_vector_enabled: bool = Field(
        default=False, validation_alias="QCOPILOT_MEMORY_VECTOR_ENABLED"
    )
    memory_recall_mode: str = Field(
        default="keyword", validation_alias="QCOPILOT_MEMORY_RECALL_MODE"
    )
    memory_policy_version: str = Field(
        default="memory-policy-v1", validation_alias="QCOPILOT_MEMORY_POLICY_VERSION"
    )
    memory_max_items: int = Field(default=12, validation_alias="QCOPILOT_MEMORY_MAX_ITEMS")
    memory_max_tokens: int = Field(default=4000, validation_alias="QCOPILOT_MEMORY_MAX_TOKENS")
    memory_max_chars_per_item: int = Field(
        default=1200, validation_alias="QCOPILOT_MEMORY_MAX_CHARS_PER_ITEM"
    )
    memory_session_ttl_days: int = Field(
        default=30, validation_alias="QCOPILOT_MEMORY_SESSION_TTL_DAYS"
    )
    memory_working_retention_hours: int = Field(
        default=24, validation_alias="QCOPILOT_MEMORY_WORKING_RETENTION_HOURS"
    )
    memory_embedding_model: str = Field(
        default="", validation_alias="QCOPILOT_MEMORY_EMBEDDING_MODEL"
    )
    memory_embedding_dimension: int = Field(
        default=1024, validation_alias="QCOPILOT_MEMORY_EMBEDDING_DIMENSION"
    )
    memory_rollout_stage: str = Field(
        default="all", validation_alias="QCOPILOT_MEMORY_ROLLOUT_STAGE"
    )
    memory_rollout_percent: int = Field(
        default=100, ge=0, le=100, validation_alias="QCOPILOT_MEMORY_ROLLOUT_PERCENT"
    )
    memory_rollout_project_ids: list[str] = Field(
        default_factory=list, validation_alias="QCOPILOT_MEMORY_ROLLOUT_PROJECT_IDS"
    )

    # Stage 8 MCP Gateway is fail-closed: enabled only exposes approved
    # bindings and never creates a connection from an arbitrary chat URL.
    mcp_enabled: bool = Field(default=True, validation_alias="QCOPILOT_MCP_ENABLED")
    mcp_http_enabled: bool = Field(default=True, validation_alias="QCOPILOT_MCP_HTTP_ENABLED")
    mcp_stdio_enabled: bool = Field(default=True, validation_alias="QCOPILOT_MCP_STDIO_ENABLED")
    mcp_sse_compat_enabled: bool = Field(
        default=False, validation_alias="QCOPILOT_MCP_SSE_COMPAT_ENABLED"
    )
    mcp_default_connect_timeout_ms: int = Field(
        default=10000, validation_alias="QCOPILOT_MCP_DEFAULT_CONNECT_TIMEOUT_MS"
    )
    mcp_default_request_timeout_ms: int = Field(
        default=60000, validation_alias="QCOPILOT_MCP_DEFAULT_REQUEST_TIMEOUT_MS"
    )
    mcp_egress_allowed_hosts: str = Field(
        default="", validation_alias="QCOPILOT_MCP_EGRESS_ALLOWED_HOSTS"
    )
    mcp_egress_allowed_networks: str = Field(
        default="", validation_alias="QCOPILOT_MCP_EGRESS_ALLOWED_NETWORKS"
    )
    mcp_result_max_bytes: int = Field(
        default=65536, validation_alias="QCOPILOT_MCP_RESULT_MAX_BYTES"
    )
    mcp_retry_max_attempts: int = Field(
        default=2, validation_alias="QCOPILOT_MCP_RETRY_MAX_ATTEMPTS"
    )
    mcp_retry_delay_seconds: float = Field(
        default=0.05, validation_alias="QCOPILOT_MCP_RETRY_DELAY_SECONDS"
    )
    mcp_resource_max_bytes: int = Field(
        default=262144, validation_alias="QCOPILOT_MCP_RESOURCE_MAX_BYTES"
    )

    # Provider credentials are intentionally empty by default.  The gateway
    # falls back to MockProvider when no credential is configured.
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_default_model: str = ""
    deepseek_router_model: str = ""
    deepseek_planner_model: str = ""
    deepseek_chat_model: str = ""

    qwen_api_key: str = ""
    dashscope_api_key: str = ""
    qwen_base_url: str = ""
    qwen_workspace_id: str = ""
    qwen_region: str = ""
    qwen_default_model: str = ""
    qwen_router_model: str = ""
    qwen_planner_model: str = ""
    qwen_chat_model: str = ""
    deepseek_thinking: bool = False
    deepseek_reasoning_effort: str = ""
    qwen_thinking: bool = False

    default_provider: str = Field(default="qwen", validation_alias="QCOPILOT_DEFAULT_PROVIDER")
    router_provider: str = Field(default="qwen", validation_alias="QCOPILOT_ROUTER_PROVIDER")
    planner_provider: str = Field(default="deepseek", validation_alias="QCOPILOT_PLANNER_PROVIDER")
    chat_provider: str = Field(default="qwen", validation_alias="QCOPILOT_CHAT_PROVIDER")
    synthesizer_provider: str = Field(
        default="qwen", validation_alias="QCOPILOT_SYNTHESIZER_PROVIDER"
    )
    tool_reasoner_provider: str = Field(
        default="deepseek", validation_alias="QCOPILOT_TOOL_REASONER_PROVIDER"
    )
    fallback_provider: str = Field(default="mock", validation_alias="QCOPILOT_FALLBACK_PROVIDER")

    llm_timeout_seconds: float = 60.0
    llm_router_timeout_seconds: float = Field(
        default=10.0, validation_alias="QCOPILOT_LLM_ROUTER_TIMEOUT_SECONDS"
    )
    llm_max_retries: int = 2
    llm_fallback_enabled: bool = True
    llm_real_fallback_enabled: bool = Field(
        default=True, validation_alias="QCOPILOT_REAL_FALLBACK_ENABLED"
    )
    llm_log_prompts: bool = False
    llm_log_responses: bool = False
    agent_max_iterations: int = Field(default=12, validation_alias="AGENT_MAX_ITERATIONS")
    agent_timeout_seconds: float = Field(
        default=180.0, validation_alias="AGENT_TIMEOUT_SECONDS"
    )
    agent_max_same_failure_reason: int = Field(
        default=2, validation_alias="AGENT_MAX_SAME_FAILURE_REASON"
    )
    agent_no_progress_limit: int = Field(
        default=2, validation_alias="AGENT_NO_PROGRESS_LIMIT"
    )

    # Authentication is opt-in for the local development profile so existing
    # component tests can run without a seeded account. Production must set
    # QCOPILOT_AUTH_REQUIRED=true and provide a non-default secret.
    auth_required: bool = Field(default=False, validation_alias="QCOPILOT_AUTH_REQUIRED")
    auth_secret: str = Field(
        default="qcopilot-development-secret-change-me",
        validation_alias="QCOPILOT_AUTH_SECRET",
    )
    auth_access_ttl_seconds: int = Field(
        default=900, validation_alias="QCOPILOT_AUTH_ACCESS_TTL_SECONDS"
    )
    auth_refresh_ttl_days: int = Field(
        default=14, validation_alias="QCOPILOT_AUTH_REFRESH_TTL_DAYS"
    )
    request_max_body_size_bytes: int = Field(
        default=128 * 1024 * 1024, validation_alias="QCOPILOT_REQUEST_MAX_BODY_SIZE_BYTES"
    )
    rate_limit_enabled: bool = Field(
        default=False, validation_alias="QCOPILOT_RATE_LIMIT_ENABLED"
    )
    rate_limit_window_seconds: int = Field(
        default=60, validation_alias="QCOPILOT_RATE_LIMIT_WINDOW_SECONDS"
    )
    rate_limit_requests_per_window: int = Field(
        default=600, validation_alias="QCOPILOT_RATE_LIMIT_REQUESTS_PER_WINDOW"
    )
    rate_limit_auth_requests_per_window: int = Field(
        default=30, validation_alias="QCOPILOT_RATE_LIMIT_AUTH_REQUESTS_PER_WINDOW"
    )
    rate_limit_agent_requests_per_window: int = Field(
        default=120, validation_alias="QCOPILOT_RATE_LIMIT_AGENT_REQUESTS_PER_WINDOW"
    )
    capability_token: str = Field(default="", validation_alias="QCOPILOT_CAPABILITY_TOKEN")
    slow_request_threshold_ms: int = Field(
        default=1000, validation_alias="QCOPILOT_SLOW_REQUEST_THRESHOLD_MS"
    )

    @property
    def allowed_frontend_origins(self) -> list[str]:
        """Return the explicit CORS allow-list without hard-coded ports."""

        configured = [
            item.strip().rstrip("/")
            for item in self.frontend_origins.split(",")
            if item.strip()
        ]
        primary = self.frontend_origin.strip().rstrip("/")
        if primary and primary not in configured:
            configured.insert(0, primary)
        return configured

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    @property
    def is_production_runtime(self) -> bool:
        """Return whether the process must fail closed as a real runtime."""

        profile = self.runtime_profile.lower().strip()
        return profile in {"production", "prod", "api"} or (
            self.repository.lower() == "postgres"
            and self.workflow_persistence.lower() == "postgres"
            and self.workflow_executor.lower() == "celery"
        )

    def runtime_diagnostics(self) -> dict[str, object]:
        """Expose non-secret startup configuration checks to readiness."""

        if not self.is_production_runtime:
            return {
                "status": "ready",
                "strict": False,
                "profile": self.runtime_profile,
                "build_revision": self.build_revision,
                "source_revision": self.source_revision,
                "config_revision": self.config_revision,
                "migration_head": self.migration_head,
                "image_digest": self.image_digest,
                "route_policy_version": self.route_policy_version,
                "query_strategy_version": self.query_strategy_version,
                "checks": {},
                "reason": "development profile; demo providers may be enabled explicitly",
            }

        checks: dict[str, bool] = {
            "repository_postgres": self.repository.lower() == "postgres",
            "workflow_persistence_postgres": self.workflow_persistence.lower() == "postgres",
            "workflow_executor_celery": self.workflow_executor.lower() == "celery",
            # A Compose/Kubernetes process must never report ready while the
            # image identity is still the unresolved placeholder.  The
            # default ``unknown`` value is retained for direct Settings-based
            # unit tests and development diagnostics; deployment manifests
            # must provide an immutable image digest.
            "image_digest_resolved": self.image_digest.strip().lower()
            not in {"", "runtime-unresolved"},
            # Stage 4 project RLS is enforced through a dedicated role.  The
            # executor switches to this role with SET LOCAL ROLE before the
            # query transaction runs; without it the connection may retain a
            # table-owner identity that can bypass PostgreSQL RLS.
            "stage4_query_role_configured": bool(self.stage4_query_role.strip()),
            # Production must never fall back to a host temp directory for
            # workflow, data asset, or knowledge files.
            "artifact_root_configured": bool(self.workflow_artifact_root.strip()),
            "data_asset_root_configured": bool(
                self.data_asset_root.strip() or self.workflow_artifact_root.strip()
            ),
            "knowledge_storage_root_configured": bool(
                self.knowledge_storage_root.strip() or self.workflow_artifact_root.strip()
            ),
            "checkpoint_postgres": self.langgraph_checkpointer.lower() == "postgres",
            "llm_not_mock": self.llm_mode.lower() != "mock",
            "llm_fallback_disabled": not self.llm_fallback_enabled,
            "llm_real_fallback_enabled": self.llm_real_fallback_enabled,
            "auth_required": self.auth_required,
            "auth_secret_configured": self._auth_secret_configured,
            "embedding_provider_qwen": self.embedding_provider.lower() == "qwen",
            "embedding_api_key_configured": bool(self.qwen_api_key or self.dashscope_api_key),
            "embedding_model_configured": bool(self.qwen_embedding_model),
            "embedding_native_dimension_1024": self.embedding_dimension == 1024,
            "embedding_storage_column_v2": self.embedding_storage_column == "embedding_v2",
            "embedding_base_url_configured": bool(self.qwen_embedding_base_url),
            "rerank_provider_qwen": self.rerank_provider.lower() == "qwen",
            "rerank_api_key_configured": bool(self.qwen_api_key or self.dashscope_api_key),
            "rerank_model_configured": self.qwen_rerank_model == "qwen3-rerank",
            "rerank_endpoint_configured": bool(
                self.qwen_rerank_base_url
                or (self.qwen_workspace_id and self.qwen_region)
            ),
        }
        selected_providers = {
            self.default_provider,
            self.router_provider,
            self.planner_provider,
            self.chat_provider,
            self.synthesizer_provider,
            self.tool_reasoner_provider,
        }
        if self.llm_real_fallback_enabled and self.fallback_provider != "mock":
            selected_providers.add(self.fallback_provider)
        provider_configured = {
            "qwen": bool(self.qwen_api_key or self.dashscope_api_key),
            "deepseek": bool(self.deepseek_api_key),
        }
        for provider in selected_providers:
            if provider in provider_configured:
                checks[f"llm_provider_{provider}_configured"] = provider_configured[provider]
            else:
                checks[f"llm_provider_{provider}_supported"] = False

        failed = [name for name, passed in checks.items() if not passed]
        return {
            "status": "ready" if not failed else "not_ready",
            "strict": True,
            "profile": self.runtime_profile,
            "build_revision": self.build_revision,
            "source_revision": self.source_revision,
            "config_revision": self.config_revision,
            "migration_head": self.migration_head,
            "image_digest": self.image_digest,
            "route_policy_version": self.route_policy_version,
            "query_strategy_version": self.query_strategy_version,
            "checks": checks,
            "failed_checks": failed,
            "reason": "all production startup checks passed"
            if not failed
            else "production runtime configuration is incomplete",
        }

    @property
    def _auth_secret_configured(self) -> bool:
        """Require a non-default secret before a production runtime is ready."""

        return bool(
            self.auth_secret
            and self.auth_secret != "qcopilot-development-secret-change-me"
            and len(self.auth_secret) >= 32
        )


@lru_cache
def get_settings(env_file: str | None = None) -> Settings:
    """Build cached settings with an explicit environment-file option.

    The default keeps the historical `.env` behavior for compatibility.  A
    caller that needs deterministic isolation can pass ``env_file=None`` to
    ``Settings`` directly or provide an explicit path here without changing
    process-global environment variables.
    """

    return Settings() if env_file is None else Settings(_env_file=env_file)




def __getattr__(name: str) -> Settings:
    """Lazily serve the legacy ``config.settings`` compatibility import.

    New code should receive a ``Settings`` instance from the composition root.
    Keeping this module-level compatibility hook for one release avoids a
    flag-day migration while removing eager settings construction during
    module import.
    """

    if name == "settings":
        logging.getLogger(__name__).debug(
            "app.core.config.settings is deprecated; inject Settings from the composition root"
        )
        return get_settings()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
