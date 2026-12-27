import pytest

from app.agent.orchestrator import CopilotOrchestrator
from app.agent.team_dispatcher import LangChainDomainTeamDispatcher
from app.core.config import settings
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.repositories.mock import MockRepository
from app.tools.registry import ToolRegistry
from app.tools.schemas import ToolContext, ToolResult


def test_domain_tool_routing_uses_explicit_specialist_mapping() -> None:
    assert LangChainDomainTeamDispatcher._agent_for_tool("data.query") == "data_agent"
    assert LangChainDomainTeamDispatcher._agent_for_tool("rag.search") == "knowledge_agent"
    assert LangChainDomainTeamDispatcher._agent_for_tool("workflow.execute") == "gis_agent"
    assert LangChainDomainTeamDispatcher._agent_for_tool("report.generate") == "report_agent"
    assert LangChainDomainTeamDispatcher._agent_for_tool("mcp.server.tool") == "mcp_agent"
    assert LangChainDomainTeamDispatcher._agent_for_tool("system.final_answer") is None


def test_domain_agent_rollout_uses_stable_cohort_bucket(monkeypatch) -> None:
    monkeypatch.setattr(settings, "agent_rollout_percentage", 0)
    assert not LangChainDomainTeamDispatcher.is_enabled_for(
        project_id="project-1", user_id="user-1", task_id="task-1"
    )

    monkeypatch.setattr(settings, "agent_rollout_percentage", 100)
    assert LangChainDomainTeamDispatcher.is_enabled_for(
        project_id="project-1", user_id="user-1", task_id="task-1"
    )

    monkeypatch.setattr(settings, "agent_rollout_percentage", 50)
    assignment = LangChainDomainTeamDispatcher.is_enabled_for(
        project_id="project-1", user_id="user-1", task_id="task-1"
    )
    assert (
        LangChainDomainTeamDispatcher.is_enabled_for(
            project_id="project-1", user_id="user-1", task_id="other-task"
        )
        is assignment
    )


@pytest.mark.asyncio
async def test_unmapped_tool_is_executed_without_unnecessary_agent_hop() -> None:
    class Executor:
        async def execute(self, tool_id, params, context, *, mode, confirmed):
            return ToolResult(
                success=True,
                tool_name=tool_id,
                result_type="text",
                data={"mode": mode, "confirmed": confirmed, "task_id": context.task_id},
            )

    dispatcher = LangChainDomainTeamDispatcher(
        gateway=object(),
        registry=ToolRegistry(),
        executor=Executor(),
    )
    result = await dispatcher.execute_step(
        tool_id="system.final_answer",
        description="compose",
        params={"message": "done"},
        tool_context=ToolContext(task_id="task-1", project_id="project-1"),
        mode="auto",
        confirmed=False,
    )

    assert result.success
    assert result.data["task_id"] == "task-1"


def test_orchestrator_feature_flag_controls_langchain_domain_teams(monkeypatch) -> None:
    gateway = LLMGateway(providers={"mock": MockLLMProvider()}, fallback_enabled=True)
    monkeypatch.setattr(settings, "agent_runtime", "legacy")
    legacy = CopilotOrchestrator(gateway=gateway)
    assert legacy.dependencies_factory(MockRepository()).domain_agent_dispatcher is None

    monkeypatch.setattr(settings, "agent_runtime", "langchain")
    enabled = CopilotOrchestrator(gateway=gateway)
    assert enabled.dependencies_factory(MockRepository()).domain_agent_dispatcher is not None
