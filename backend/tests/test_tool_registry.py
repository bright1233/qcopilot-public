import pytest

from app.core.config import settings
from app.tools.executor import ToolExecutor
from app.tools.registry import build_default_registry
from app.tools.schemas import ToolContext


def test_default_registry_filters_by_mode() -> None:
    registry = build_default_registry()
    names = {definition.name for definition in registry.filter(mode="rag")}
    assert "rag.search" in names
    assert "workflow.execute_mock" not in names


def test_unknown_tool_is_not_available() -> None:
    registry = build_default_registry()
    with pytest.raises(KeyError):
        registry.get("gis.super_tool")


def test_production_registry_excludes_demo_tools(monkeypatch) -> None:
    monkeypatch.setattr(settings, "runtime_profile", "production")
    monkeypatch.setattr(settings, "repository", "postgres")
    monkeypatch.setattr(settings, "workflow_persistence", "postgres")
    monkeypatch.setattr(settings, "workflow_executor", "celery")

    registry = build_default_registry()
    definitions = registry.list()

    assert all(not item.is_demo for item in definitions)
    assert all("mock" not in item.tags for item in definitions)
    assert "data.layer.search" not in registry.list_ids()
    assert "workflow.generate_mock" not in registry.list_ids()
    assert "workflow.execute_mock" not in registry.list_ids()


def test_production_registry_rejects_explicit_demo_tools(monkeypatch) -> None:
    monkeypatch.setattr(settings, "runtime_profile", "production")
    monkeypatch.setattr(settings, "repository", "postgres")
    monkeypatch.setattr(settings, "workflow_persistence", "postgres")
    monkeypatch.setattr(settings, "workflow_executor", "celery")

    with pytest.raises(RuntimeError, match="cannot register demo tools"):
        build_default_registry(include_demo_tools=True)


def test_development_registry_keeps_demo_tools_explicitly() -> None:
    registry = build_default_registry(include_demo_tools=True)

    assert registry.get("workflow.execute_mock").definition.is_demo is True
    assert registry.get("data.layer.search").definition.source_type == "demo"


@pytest.mark.asyncio
async def test_executor_validates_confirmation_and_executes_mock() -> None:
    executor = ToolExecutor(build_default_registry())
    context = ToolContext(
        task_id="task_test",
        project_id="project_001",
        permissions=["data.read", "workflow.execute"],
    )
    waiting = await executor.execute("workflow.execute_mock", {}, context, mode="workflow")
    assert waiting.success is False
    assert waiting.error and waiting.error.code == "TOOL_CONFIRMATION_REQUIRED"

    result = await executor.execute(
        "data.query", {"message": "查询成矿概率"}, context, mode="query"
    )
    assert result.success is True
    assert result.data["layer"]["is_ai"] is True


@pytest.mark.asyncio
async def test_executor_rejects_missing_project_context() -> None:
    executor = ToolExecutor(build_default_registry())
    context = ToolContext(task_id="task_missing_project", project_id=None)

    result = await executor.execute(
        "data.query", {"message": "查询成矿概率"}, context, mode="query"
    )

    assert result.success is False
    assert result.error and result.error.code == "MISSING_PROJECT_CONTEXT"


@pytest.mark.asyncio
async def test_executor_rechecks_tool_permissions_at_execution_boundary() -> None:
    executor = ToolExecutor(build_default_registry())
    context = ToolContext(
        task_id="task_missing_tool_permission",
        project_id="project_001",
        permissions=["knowledge.read"],
    )

    result = await executor.execute(
        "data.query", {"message": "查询成矿概率"}, context, mode="query"
    )

    assert result.success is False
    assert result.error and result.error.code == "TOOL_PERMISSION_DENIED"
    assert result.error.details["cause"]["required"] == ["data.read"]


@pytest.mark.asyncio
async def test_executor_rejects_input_project_scope_mismatch() -> None:
    executor = ToolExecutor(build_default_registry())
    context = ToolContext(
        task_id="task_cross_project_input",
        project_id="project_a",
        permissions=["knowledge.read"],
    )

    result = await executor.execute(
        "rag.search",
        {"project_id": "project_b", "query": "跨项目检索"},
        context,
        mode="rag",
    )

    assert result.success is False
    assert result.error and result.error.code == "TOOL_PROJECT_SCOPE_DENIED"


@pytest.mark.asyncio
async def test_real_rag_search_keeps_stable_output_contract_without_evidence() -> None:
    executor = ToolExecutor(build_default_registry())
    context = ToolContext(
        task_id="task_rag", project_id="project_001", permissions=["knowledge.read"]
    )
    result = await executor.execute(
        "rag.search",
        {"query": "2028 年新增储量", "knowledge_base_ids": []},
        context,
        mode="rag",
    )
    assert result.success is True
    assert result.data["query"] == "2028 年新增储量"
    assert "answer" in result.data
    assert "evidences" in result.data
    assert "citations" in result.data
    assert "retrieval_summary" in result.data
    assert result.data["no_evidence"] is True
    assert result.data["answer_validation"]["valid"] is True
