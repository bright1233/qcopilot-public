import pytest
from pydantic import ValidationError

from app.mission.agents import AgentRegistry
from app.mission.plan import (
    MissionPlan,
    MissionPlanRepairer,
    MissionPlanValidator,
    MissionStep,
)
from app.tools.registry import ToolRegistry
from app.tools.schemas import ToolDefinition


def _registry() -> ToolRegistry:
    registry = ToolRegistry()
    for name, category, confirmation in (
        ("data.query", "data", False),
        ("rag.search", "rag", False),
        ("workflow.execute", "workflow", True),
    ):
        registry.register(
            ToolDefinition(
                name=name,
                display_name=name,
                description=name,
                category=category,
                requires_confirmation=confirmation,
                allowed_modes=["auto"],
            ),
            lambda _params, _context: None,  # type: ignore[arg-type]
        )
    return registry


def _plan(*steps: MissionStep) -> MissionPlan:
    return MissionPlan(
        mission_goal="评估项目风险",
        project_id="project_001",
        steps=list(steps),
        budget={"max_tool_calls": 10, "max_delegations": 10},
        confirmation_policy={"required": False},
    )


def test_valid_plan_has_a_deterministic_topological_order() -> None:
    plan = _plan(
        MissionStep(
            step_id="data",
            step_type="data",
            agent_id="data_agent",
            goal="查询监测数据",
            allowed_tools=["data.query"],
            output_contract={"type": "DataEvidence"},
        ),
        MissionStep(
            step_id="knowledge",
            step_type="knowledge",
            agent_id="knowledge_agent",
            goal="查询规范证据",
            dependencies=["data"],
            allowed_tools=["rag.search"],
            output_contract={"type": "KnowledgeEvidencePackage"},
        ),
    )
    result = MissionPlanValidator(_registry(), AgentRegistry.default()).validate(plan)
    assert result.valid is True
    assert result.ordered_step_ids == ["data", "knowledge"]


def test_cycle_unknown_agent_and_unknown_tool_fail_closed() -> None:
    plan = _plan(
        MissionStep(
            step_id="a",
            step_type="data",
            agent_id="agent_superuser",
            goal="bad",
            dependencies=["b"],
            allowed_tools=["shell.exec"],
            output_contract={"type": "Bad"},
        ),
        MissionStep(
            step_id="b",
            step_type="data",
            agent_id="data_agent",
            goal="bad",
            dependencies=["a"],
            allowed_tools=["data.query"],
            output_contract={"type": "Bad"},
        ),
    )
    result = MissionPlanValidator(_registry(), AgentRegistry.default()).validate(plan)
    assert result.valid is False
    assert any("agent" in error for error in result.errors)
    assert any("未注册" in error or "not registered" in error for error in result.errors)
    assert any("环" in error or "cycle" in error for error in result.errors)


def test_high_risk_tool_requires_step_or_mission_confirmation() -> None:
    plan = _plan(
        MissionStep(
            step_id="gis",
            step_type="gis",
            agent_id="gis_agent",
            goal="执行工作流",
            allowed_tools=["workflow.execute"],
            output_contract={"type": "ArtifactRefs"},
        )
    )
    result = MissionPlanValidator(_registry(), AgentRegistry.default()).validate(plan)
    assert result.valid is False
    assert any("确认" in error or "confirmation" in error for error in result.errors)


def test_plan_schema_rejects_forbidden_free_reasoning_step() -> None:
    with pytest.raises(ValidationError):
        MissionStep(
            step_id="think",
            step_type="agent_think",
            agent_id="data_agent",
            goal="不要保存私有推理",
            allowed_tools=[],
            output_contract={"type": "Bad"},
        )


def test_repair_is_bounded_and_does_not_authorize_unknown_tools() -> None:
    plan = _plan(
        MissionStep(
            step_id="bad",
            step_type="data",
            agent_id="data_agent",
            goal="bad",
            allowed_tools=["shell.exec"],
            output_contract={"type": "Bad"},
        )
    )
    repair = MissionPlanRepairer(MissionPlanValidator(_registry(), AgentRegistry.default()))
    result = repair.repair(plan)
    assert result.status == "planning_failed"
    assert result.attempts <= 2
