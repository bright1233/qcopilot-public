from app.mission.agents import AgentRegistry
from app.mission.tool_candidates import ToolCandidateResolver
from app.tools.registry import ToolRegistry
from app.tools.schemas import AnyToolInput, ToolDefinition


async def _handler(_params, _context):
    return {"ok": True}


def _registry(count: int = 120) -> ToolRegistry:
    registry = ToolRegistry()
    for index in range(count):
        registry.register(
            ToolDefinition(
                name=f"mcp.catalog.tool_{index:03d}",
                display_name=f"Catalog Tool {index}",
                description="readonly geological catalog lookup",
                category="mcp",
                tags=["mcp", "external", "readonly"],
                permissions=["mcp.tool.execute"],
            ),
            _handler,
            AnyToolInput,
        )
    return registry


def test_candidate_resolver_returns_bounded_permission_filtered_projection() -> None:
    result = ToolCandidateResolver(_registry(), AgentRegistry.default()).resolve(
        agent_id="mcp_agent",
        query="readonly geological catalog",
        project_id="project_001",
        permissions={"mcp.tool.execute"},
        capability_tags={"readonly"},
        top_n=10,
    )
    assert result.total_tool_count == 120
    assert result.candidate_count == 10
    assert len(result.candidates) == 10
    assert result.selected_tool == "mcp.catalog.tool_000"


def test_candidate_resolver_does_not_leak_tools_without_permission() -> None:
    result = ToolCandidateResolver(_registry(20), AgentRegistry.default()).resolve(
        agent_id="mcp_agent",
        query="catalog",
        project_id="project_001",
        permissions=set(),
    )
    assert result.candidate_count == 0
    assert result.selected_tool is None
