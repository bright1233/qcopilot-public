from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine

from app.db.base import Base
from app.db.models import Project
from app.mission.agents import AgentRegistry
from app.mission.celery_tasks import _trusted_context_payload
from app.mission.plan import MissionPlan, MissionStep
from app.mission.runtime import MissionRepository
from app.mission.specialized import AgentToolCall
from app.mission.supervisor import MissionSupervisor, SupervisorError
from app.tools.registry import ToolRegistry
from app.tools.schemas import ToolContext, ToolDefinition, ToolResult


class Executor:
    async def execute(self, tool_name, params, context, **_kwargs):
        return ToolResult(
            success=True,
            tool_name=tool_name,
            result_type="data",
            data={"result_id": "result_supervisor", "statistics": {"count": 1}},
            duration_ms=1,
        )


def _setup(tmp_path):
    url = f"sqlite:///{tmp_path / 'supervisor.db'}"
    Base.metadata.create_all(create_engine(url))
    repository = MissionRepository(url)
    with repository.session_factory() as session:
        session.add(
            Project(
                id="project_001",
                name="Supervisor Test",
                description="",
                status="active",
                updated_at=datetime.now(UTC),
                metadata_json={},
            )
        )
        session.commit()
    registry = ToolRegistry()
    registry.register(
        ToolDefinition(
            name="data.query",
            display_name="data.query",
            description="query",
            category="data",
        ),
        lambda _params, _context: None,  # type: ignore[arg-type]
    )
    return repository, registry


def _plan() -> MissionPlan:
    return MissionPlan(
        mission_goal="查询项目数据",
        project_id="project_001",
        steps=[
            MissionStep(
                step_id="data",
                step_type="data",
                agent_id="data_agent",
                goal="查询数据",
                allowed_tools=["data.query"],
                output_contract={"type": "DataEvidence"},
            )
        ],
        budget={"max_tool_calls": 2},
    )


def test_mission_worker_context_uses_server_permission_snapshot() -> None:
    context = _trusted_context_payload(
        {
            "user_id": "stale_user",
            "project_id": "project_001",
            "permissions": ["*"],
            "task_id": "persisted_task",
        },
        {
            "user_id": "current_user",
            "project_id": "project_001",
            "permissions": ["data.read"],
        },
        "celery_task",
    )

    assert context["user_id"] == "current_user"
    assert context["project_id"] == "project_001"
    assert context["permissions"] == ["data.read"]
    assert context["task_id"] == "persisted_task"


@pytest.mark.asyncio
async def test_supervisor_persists_delegation_and_finalizes_from_structured_result(
    tmp_path,
) -> None:
    repository, registry = _setup(tmp_path)
    supervisor = MissionSupervisor(
        repository,
        registry,
        AgentRegistry.default(),
        executor=Executor(),
    )
    supervisor.submit(_plan(), mission_id="mission_supervisor", run_id="run_supervisor")
    snapshot = await supervisor.run(
        "run_supervisor",
        calls_by_step={"data": [AgentToolCall(tool_id="data.query")]},
        context=ToolContext(user_id="user_001", project_id="project_001", task_id="task_001"),
        permission_snapshot={
            "user_id": "user_001",
            "project_id": "project_001",
            "allowed_tool_ids": ["data.query"],
        },
    )
    assert snapshot["run"]["status"] == "completed"
    assert snapshot["steps"]["data"]["status"] == "completed"


@pytest.mark.asyncio
async def test_supervisor_rechecks_persisted_project_scope_at_worker_boundary(tmp_path) -> None:
    repository, registry = _setup(tmp_path)
    supervisor = MissionSupervisor(
        repository,
        registry,
        AgentRegistry.default(),
        executor=Executor(),
    )
    supervisor.submit(_plan(), mission_id="mission_scope", run_id="run_scope")
    with pytest.raises(SupervisorError, match="project scope"):
        await supervisor.run(
            "run_scope",
            calls_by_step={"data": [AgentToolCall(tool_id="data.query")]},
            context=ToolContext(user_id="user_001", project_id="project_b", task_id="task_scope"),
            permission_snapshot={
                "user_id": "user_001",
                "project_id": "project_001",
                "allowed_tool_ids": ["data.query"],
            },
        )


def test_supervisor_rejects_invalid_plan_before_persistence(tmp_path) -> None:
    repository, registry = _setup(tmp_path)
    supervisor = MissionSupervisor(
        repository, registry, AgentRegistry.default(), executor=Executor()
    )
    invalid = _plan().model_copy(
        update={
            "steps": [
                _plan().steps[0].model_copy(update={"allowed_tools": ["shell.exec"]})
            ]
        }
    )
    with pytest.raises(SupervisorError):
        supervisor.submit(invalid, mission_id="mission_invalid", run_id="run_invalid")


@pytest.mark.asyncio
async def test_supervisor_evaluates_structured_condition_and_skips_step(tmp_path) -> None:
    repository, registry = _setup(tmp_path)
    supervisor = MissionSupervisor(
        repository,
        registry,
        AgentRegistry.default(),
        executor=Executor(),
    )
    plan = _plan().model_copy(
        update={
            "steps": [
                _plan().steps[0],
                MissionStep(
                    step_id="optional_data",
                    step_type="data",
                    agent_id="data_agent",
                    goal="仅在风险数大于十时查询",
                    dependencies=["data"],
                    allowed_tools=["data.query"],
                    output_contract={"type": "DataEvidence"},
                    condition={
                        "operator": "gt",
                        "fact_ref": "data.count",
                        "value": 10,
                    },
                ),
            ]
        }
    )
    supervisor.submit(plan, mission_id="mission_condition", run_id="run_condition")
    snapshot = await supervisor.run(
        "run_condition",
        calls_by_step={"data": [AgentToolCall(tool_id="data.query")]},
        context=ToolContext(
            user_id="user_001", project_id="project_001", task_id="task_condition"
        ),
        permission_snapshot={
            "user_id": "user_001",
            "project_id": "project_001",
            "allowed_tool_ids": ["data.query"],
        },
    )
    assert snapshot["run"]["status"] == "completed"
    assert snapshot["steps"]["optional_data"]["status"] == "skipped"
