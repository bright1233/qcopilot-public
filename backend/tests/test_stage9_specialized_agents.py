import pytest

from app.mission.agents import AgentRegistry
from app.mission.context import ContextRef
from app.mission.delegation import DelegationRequest
from app.mission.specialized import (
    AgentToolCall,
    DataAgent,
    GISAgent,
    KnowledgeAgent,
    MCPAgent,
    ReportAgentAdapter,
    SpecializedAgentError,
)
from app.tools.registry import ToolRegistry
from app.tools.schemas import ToolContext, ToolDefinition, ToolResult


class RecordingExecutor:
    def __init__(self, results: dict[str, ToolResult]) -> None:
        self.results = results
        self.calls: list[str] = []

    async def execute(self, tool_name, params, context, **_kwargs):
        self.calls.append(tool_name)
        return self.results[tool_name]


def _registry() -> ToolRegistry:
    registry = ToolRegistry()
    for name, category in (
        ("data.query", "data"),
        ("rag.search", "rag"),
        ("workflow.search", "workflow"),
        ("workflow.generate", "workflow"),
        ("workflow.execute", "workflow"),
        ("report.plan", "report"),
        ("mcp.stage8.readonly.lookup", "mcp"),
    ):
        registry.register(
            ToolDefinition(
                name=name,
                display_name=name,
                description=name,
                category=category,
                tags=[category],
            ),
            lambda _params, _context: None,  # type: ignore[arg-type]
        )
    return registry


def _request(agent_id: str, tools: list[str]) -> DelegationRequest:
    return DelegationRequest(
        delegation_id=f"delegation_{agent_id}",
        mission_run_id="run_001",
        step_id=f"step_{agent_id}",
        agent_id=agent_id,
        goal="执行结构化专业任务",
        project_id="project_001",
        input_refs=[
            ContextRef(
                ref_type="user_input",
                ref_id="input_001",
                project_id="project_001",
                mission_run_id="run_001",
            )
        ],
        allowed_tool_ids=tools,
        expected_output_schema={"type": "StructuredResult"},
        permission_snapshot={
            "user_id": "user_001",
            "project_id": "project_001",
            "allowed_tool_ids": tools,
        },
        budget={"max_tool_calls": 5},
    )


def _context() -> ToolContext:
    return ToolContext(user_id="user_001", project_id="project_001", task_id="task_001")


@pytest.mark.asyncio
async def test_data_agent_reuses_data_query_and_returns_source_ref() -> None:
    executor = RecordingExecutor(
        {
            "data.query": ToolResult(
                success=True,
                tool_name="data.query",
                result_type="data",
                data={"result_id": "result_001", "statistics": {"count": 2}},
            )
        }
    )
    result = await DataAgent(_registry(), AgentRegistry.default(), executor).run(
        _request("data_agent", ["data.query"]), [AgentToolCall(tool_id="data.query")], _context()
    )
    assert result.status == "completed"
    assert "data_query:result_001" in result.evidence_refs
    assert executor.calls == ["data.query"]


@pytest.mark.asyncio
async def test_knowledge_agent_marks_missing_evidence_instead_of_inventing() -> None:
    executor = RecordingExecutor(
        {
            "rag.search": ToolResult(
                success=True,
                tool_name="rag.search",
                result_type="rag",
                data={"citations": []},
            )
        }
    )
    result = await KnowledgeAgent(_registry(), AgentRegistry.default(), executor).run(
        _request("knowledge_agent", ["rag.search"]),
        [AgentToolCall(tool_id="rag.search")],
        _context(),
    )
    assert result.status == "completed"
    assert result.missing_information
    assert result.evidence_refs == []


@pytest.mark.asyncio
async def test_gis_and_mcp_agents_cannot_bypass_existing_tool_registry() -> None:
    executor = RecordingExecutor({})
    with pytest.raises(SpecializedAgentError):
        await GISAgent(_registry(), AgentRegistry.default(), executor).run(
            _request("gis_agent", ["rasterio.direct"]),
            [AgentToolCall(tool_id="rasterio.direct")],
            _context(),
        )
    with pytest.raises(SpecializedAgentError):
        await MCPAgent(_registry(), AgentRegistry.default(), executor).run(
            _request("mcp_agent", ["mcp.stage8.readonly.lookup"]),
            [AgentToolCall(tool_id="https://arbitrary.example/tool")],
            _context(),
        )


@pytest.mark.asyncio
async def test_report_adapter_uses_report_contract() -> None:
    executor = RecordingExecutor(
        {
            "report.plan": ToolResult(
                success=True,
                tool_name="report.plan",
                result_type="report",
                data={"planId": "report_version_001"},
            )
        }
    )
    result = await ReportAgentAdapter(_registry(), AgentRegistry.default(), executor).run(
        _request("report_agent", ["report.plan"]),
        [
            AgentToolCall(
                tool_id="report.plan",
                params={"report_type": "project_summary", "user_request": "生成报告"},
            )
        ],
        _context(),
    )
    assert result.status == "completed"
    assert result.facts["plan_id"] == "report_version_001"
