import pytest

from app.mission.agents import AgentRegistry
from app.mission.context import ContextRef
from app.mission.delegation import (
    DelegationContractError,
    DelegationRequest,
    DelegationResult,
    DelegationValidator,
)
from app.tools.registry import ToolRegistry
from app.tools.schemas import ToolDefinition


def _registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolDefinition(
            name="data.query",
            display_name="data.query",
            description="query",
            category="data",
            allowed_modes=["auto"],
        ),
        lambda _params, _context: None,  # type: ignore[arg-type]
    )
    registry.register(
        ToolDefinition(
            name="report.generate",
            display_name="report.generate",
            description="report",
            category="report",
            allowed_modes=["auto"],
        ),
        lambda _params, _context: None,  # type: ignore[arg-type]
    )
    return registry


def _request(**changes) -> DelegationRequest:
    payload = {
        "delegation_id": "delegation_001",
        "mission_run_id": "run_001",
        "step_id": "step_data",
        "agent_id": "data_agent",
        "goal": "查询监测数据",
        "project_id": "project_001",
        "input_refs": [
            ContextRef(
                ref_type="user_input",
                ref_id="input_001",
                project_id="project_001",
                mission_run_id="run_001",
            )
        ],
        "allowed_tool_ids": ["data.query"],
        "expected_output_schema": {"type": "DataEvidence"},
        "evidence_requirements": ["query_result"],
        "artifact_requirements": [],
        "permission_snapshot": {
            "user_id": "user_001",
            "project_id": "project_001",
            "allowed_tool_ids": ["data.query"],
        },
        "budget": {"max_tool_calls": 2, "max_retries": 1},
        "timeout_seconds": 180,
        "retry_policy": {"max_retries": 1},
    }
    payload.update(changes)
    return DelegationRequest(**payload)


def test_delegation_contract_is_typed_bounded_and_scoped() -> None:
    validator = DelegationValidator(_registry(), AgentRegistry.default())
    result = validator.validate(_request())
    assert result.valid is True
    assert result.allowed_tool_ids == ["data.query"]


def test_delegation_cannot_cross_agent_tool_scope_or_project_scope() -> None:
    validator = DelegationValidator(_registry(), AgentRegistry.default())
    with pytest.raises(DelegationContractError):
        validator.require_valid(_request(agent_id="report_agent"))
    with pytest.raises(DelegationContractError):
        validator.require_valid(
            _request(
                input_refs=[
                    ContextRef(
                        ref_type="query_result",
                        ref_id="other",
                        project_id="project_002",
                        mission_run_id="run_001",
                    )
                ]
            )
        )


def test_delegation_result_requires_structured_refs_not_free_text_only() -> None:
    result = DelegationResult(
        status="completed",
        summary="已完成查询",
        facts={"count": 2},
        evidence_refs=["query_result:result_001"],
        artifact_refs=[],
        tool_execution_refs=["query_execution_001"],
        missing_information=[],
        warnings=[],
        cost={"tool_calls": 1},
        duration_ms=10,
    )
    assert result.facts["count"] == 2
    assert result.evidence_refs == ["query_result:result_001"]
