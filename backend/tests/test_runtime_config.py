from app.core.config import Settings


def test_development_runtime_does_not_require_production_dependencies() -> None:
    configured = Settings(
        runtime_profile="development",
        repository="memory",
        workflow_persistence="memory",
        workflow_executor="local",
        langgraph_checkpointer="memory",
    )

    diagnostics = configured.runtime_diagnostics()

    assert diagnostics["status"] == "ready"
    assert diagnostics["strict"] is False


def test_production_runtime_fails_closed_for_memory_and_mock_configuration() -> None:
    configured = Settings(
        runtime_profile="production",
        repository="memory",
        workflow_persistence="memory",
        workflow_executor="local",
        langgraph_checkpointer="memory",
        stage4_query_role="",
        llm_mode="mock",
        llm_fallback_enabled=True,
        auth_required=False,
        auth_secret="",
        qwen_api_key="",
        dashscope_api_key="",
        deepseek_api_key="",
    )

    diagnostics = configured.runtime_diagnostics()

    assert diagnostics["status"] == "not_ready"
    assert diagnostics["strict"] is True
    assert "repository_postgres" in diagnostics["failed_checks"]
    assert "stage4_query_role_configured" in diagnostics["failed_checks"]
    assert "llm_fallback_disabled" in diagnostics["failed_checks"]
    assert "auth_required" in diagnostics["failed_checks"]
    assert "auth_secret_configured" in diagnostics["failed_checks"]


def test_production_runtime_reports_only_non_secret_configuration_facts() -> None:
    configured = Settings(
        runtime_profile="production",
        repository="postgres",
        workflow_persistence="postgres",
        workflow_executor="celery",
        langgraph_checkpointer="postgres",
        stage4_query_role="qcopilot_stage4_reader",
        llm_mode="real",
        llm_fallback_enabled=False,
        auth_required=True,
        auth_secret="a-production-secret-that-is-long-enough-123456",
        workflow_artifact_root="/var/lib/qcopilot/artifacts",
        qwen_api_key="qwen-secret",
        deepseek_api_key="deepseek-secret",
        embedding_provider="qwen",
        embedding_dimension=1024,
        embedding_storage_column="embedding_v2",
        qwen_embedding_model="text-embedding-v4",
        qwen_embedding_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        rerank_provider="qwen",
        qwen_rerank_model="qwen3-rerank",
        qwen_rerank_base_url="https://workspace.cn-hangzhou.maas.aliyuncs.com/compatible-api/v1",
    )

    diagnostics = configured.runtime_diagnostics()
    serialized = str(diagnostics)

    assert diagnostics["status"] == "ready"
    assert "qwen-secret" not in serialized
    assert "deepseek-secret" not in serialized
    assert diagnostics["source_revision"] == "workspace"
    assert diagnostics["config_revision"] == "unversioned"
    assert diagnostics["migration_head"] == "unknown"
    assert diagnostics["image_digest"] == "unknown"


def test_production_runtime_requires_auth_even_when_dependencies_are_ready() -> None:
    configured = Settings(
        runtime_profile="production",
        repository="postgres",
        workflow_persistence="postgres",
        workflow_executor="celery",
        langgraph_checkpointer="postgres",
        stage4_query_role="qcopilot_stage4_reader",
        llm_mode="real",
        llm_fallback_enabled=False,
        auth_required=False,
        auth_secret="a-production-secret-that-is-long-enough-123456",
        qwen_api_key="qwen-secret",
        deepseek_api_key="deepseek-secret",
        embedding_provider="qwen",
        embedding_dimension=1024,
        embedding_storage_column="embedding_v2",
        qwen_embedding_model="text-embedding-v4",
        qwen_embedding_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        rerank_provider="qwen",
        qwen_rerank_model="qwen3-rerank",
        qwen_rerank_base_url="https://workspace.cn-hangzhou.maas.aliyuncs.com/compatible-api/v1",
    )

    diagnostics = configured.runtime_diagnostics()

    assert diagnostics["status"] == "not_ready"
    assert "auth_required" in diagnostics["failed_checks"]


def test_production_runtime_rejects_unresolved_image_placeholder() -> None:
    configured = Settings(
        runtime_profile="production",
        image_digest="runtime-unresolved",
    )

    diagnostics = configured.runtime_diagnostics()

    assert "image_digest_resolved" in diagnostics["failed_checks"]


def test_cors_origins_are_explicit_and_not_hard_coded() -> None:
    configured = Settings(
        frontend_origin="https://qcopilot.example.com/",
        frontend_origins="https://qcopilot.example.com, https://admin.example.com/",
    )

    assert configured.allowed_frontend_origins == [
        "https://qcopilot.example.com",
        "https://admin.example.com",
    ]
