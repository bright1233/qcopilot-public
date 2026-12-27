import pytest

from app.mission.agents import AgentRegistry, UnknownAgentError


def test_stage9_registry_is_code_controlled_and_allowlisted() -> None:
    registry = AgentRegistry.default()
    assert registry.ids() == {
        "data_agent",
        "knowledge_agent",
        "gis_agent",
        "mcp_agent",
        "report_agent",
        "review_agent",
    }
    assert all(policy.enabled for policy in registry.list())


def test_agent_policy_keeps_specialized_tool_scopes_separate() -> None:
    registry = AgentRegistry.default()
    assert "data.query" in registry.get("data_agent").allowed_tool_ids
    assert "report.plan" not in registry.get("data_agent").allowed_tool_ids
    assert "workflow.execute" in registry.get("gis_agent").allowed_tool_ids
    assert "shell" not in registry.get("mcp_agent").allowed_tool_tags
    assert registry.get("report_agent").model_policy.structured_output_schema


def test_unknown_agent_fails_closed() -> None:
    with pytest.raises(UnknownAgentError):
        AgentRegistry.default().get("agent_superuser")
