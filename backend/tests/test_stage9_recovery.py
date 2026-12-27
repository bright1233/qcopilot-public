from datetime import UTC, datetime

from sqlalchemy import create_engine

from app.db.base import Base
from app.db.models import Project
from app.mission.delegation import DelegationRequest
from app.mission.plan import MissionPlan, MissionStep
from app.mission.recovery import ChildRuntimeStatus, MissionRecoveryService
from app.mission.runtime import MissionRepository


def _setup(tmp_path):
    url = f"sqlite:///{tmp_path / 'recovery.db'}"
    Base.metadata.create_all(create_engine(url))
    repository = MissionRepository(url)
    with repository.session_factory() as session:
        session.add(
            Project(
                id="project_001",
                name="Recovery Test",
                description="",
                status="active",
                updated_at=datetime.now(UTC),
                metadata_json={},
            )
        )
        session.commit()
    plan = MissionPlan(
        mission_goal="恢复测试",
        project_id="project_001",
        steps=[
            MissionStep(
                step_id="data",
                step_type="data",
                agent_id="data_agent",
                goal="查询",
                allowed_tools=["data.query"],
                output_contract={"type": "DataEvidence"},
            )
        ],
        budget={"max_tool_calls": 2},
    )
    repository.create_mission(plan, mission_id="mission_recovery")
    repository.create_run("mission_recovery", run_id="run_recovery")
    repository.refresh_ready_steps("run_recovery")
    repository.mark_step_running("run_recovery", "data")
    return repository


def _delegation(run_id: str) -> DelegationRequest:
    return DelegationRequest(
        delegation_id="delegation_recovery_001",
        mission_run_id=run_id,
        step_id="mission_recovery_step_data",
        agent_id="data_agent",
        goal="查询",
        project_id="project_001",
        allowed_tool_ids=["data.query"],
        expected_output_schema={"type": "DataEvidence"},
        permission_snapshot={"project_id": "project_001", "allowed_tool_ids": ["data.query"]},
        budget={"max_tool_calls": 1},
    )


def test_recovery_reconciles_completed_child_without_duplicate_dispatch(tmp_path) -> None:
    repository = _setup(tmp_path)
    repository.create_delegation(_delegation("run_recovery"), step_run_id="run_recovery_step_data")
    recovery = MissionRecoveryService(repository)
    result = recovery.reconcile(
        "run_recovery",
        lambda _refs: ChildRuntimeStatus(status="completed", output={"result_id": "result_1"}),
    )
    assert result.completed_steps == ["data"]
    assert recovery.should_dispatch("delegation_recovery_001") is False
    assert repository.get_run_snapshot("run_recovery")["steps"]["data"]["status"] == "completed"


def test_unknown_child_outcome_is_propagated_not_retried(tmp_path) -> None:
    repository = _setup(tmp_path)
    repository.create_delegation(_delegation("run_recovery"), step_run_id="run_recovery_step_data")
    recovery = MissionRecoveryService(repository)
    result = recovery.reconcile(
        "run_recovery",
        lambda _refs: ChildRuntimeStatus(status="unknown", error_code="MCP_UNKNOWN_OUTCOME"),
    )
    assert result.uncertain_steps == ["data"]
    assert result.retryable_steps == []
    snapshot = repository.get_run_snapshot("run_recovery")
    assert snapshot["steps"]["data"]["status"] == "waiting_dependency"
