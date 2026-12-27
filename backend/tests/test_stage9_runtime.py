from datetime import UTC, datetime

from sqlalchemy import create_engine

from app.db.base import Base
from app.db.models import Project
from app.mission.plan import MissionPlan, MissionStep
from app.mission.runtime import MissionRepository, MissionScheduler


def _plan() -> MissionPlan:
    return MissionPlan(
        mission_goal="测试持久化 Mission",
        project_id="project_001",
        steps=[
            MissionStep(
                step_id="data",
                step_type="data",
                agent_id="data_agent",
                goal="查询数据",
                allowed_tools=["data.query"],
                output_contract={"type": "DataEvidence"},
            ),
            MissionStep(
                step_id="report",
                step_type="report",
                agent_id="report_agent",
                goal="生成报告",
                dependencies=["data"],
                allowed_tools=["report.plan"],
                output_contract={"type": "ReportArtifact"},
            ),
        ],
        budget={"max_tool_calls": 10},
    )


def _repository(tmp_path) -> MissionRepository:
    repository = MissionRepository(f"sqlite:///{tmp_path / 'mission.db'}")
    Base.metadata.create_all(create_engine(repository.database_url))
    from app.db.session import build_engine

    with repository.session_factory() as session:
        session.add(
            Project(
                id="project_001",
                name="Mission Test",
                description="",
                status="active",
                updated_at=datetime.now(UTC),
                metadata_json={},
            )
        )
        session.commit()
    del build_engine
    return repository


def test_persistent_scheduler_resolves_dependencies_and_replays_events(tmp_path) -> None:
    repository = _repository(tmp_path)
    plan = _plan()
    repository.create_mission(plan, mission_id="mission_test")
    repository.create_run("mission_test", run_id="mission_run_test")
    scheduler = MissionScheduler(repository)

    assert scheduler.tick("mission_run_test") == ["data"]
    repository.mark_step_running("mission_run_test", "data")
    repository.complete_step("mission_run_test", "data", {"fact": {"count": 1}})
    assert scheduler.tick("mission_run_test") == ["report"]
    repository.record_event("mission_run_test", "mission.step.completed", {"step_id": "data"})
    repository.record_event("mission_run_test", "mission.step.ready", {"step_id": "report"})
    events = repository.list_events("mission_run_test")
    assert [item["sequence"] for item in events] == list(range(1, len(events) + 1))
    assert len(repository.list_events("mission_run_test", after_sequence=1)) == len(events) - 1


def test_mission_metadata_keeps_structured_source_link(tmp_path) -> None:
    repository = _repository(tmp_path)
    plan = _plan().model_copy(
        update={
            "metadata": {
                "source": "copilot",
                "copilot_task_id": "task_001",
                "budget": {"max_tool_calls": 999},
            }
        }
    )
    repository.create_mission(plan, mission_id="mission_metadata")
    snapshot = repository.get_mission("mission_metadata")

    assert snapshot["metadata"]["source"] == "copilot"
    assert snapshot["metadata"]["copilot_task_id"] == "task_001"
    # The durable Mission budget is authoritative even when caller metadata
    # contains a colliding key.
    assert snapshot["metadata"]["budget"] == plan.budget


def test_pause_resume_and_cancel_preserve_running_child_uncertainty(tmp_path) -> None:
    repository = _repository(tmp_path)
    repository.create_mission(_plan(), mission_id="mission_control")
    repository.create_run("mission_control", run_id="mission_run_control")
    scheduler = MissionScheduler(repository)
    scheduler.tick("mission_run_control")
    repository.pause_run("mission_run_control")
    assert scheduler.tick("mission_run_control") == []
    repository.resume_run("mission_run_control")
    assert scheduler.tick("mission_run_control") == ["data"]
    repository.mark_step_running("mission_run_control", "data")
    repository.cancel_run("mission_run_control")
    snapshot = repository.get_run_snapshot("mission_run_control")
    assert snapshot["run"]["cancel_requested"] is True
    assert snapshot["run"]["status"] == "running"
    assert snapshot["steps"]["data"]["status"] == "running"


def test_mission_list_exposes_latest_persistent_run(tmp_path) -> None:
    repository = _repository(tmp_path)
    repository.create_mission(_plan(), mission_id="mission_list")
    repository.create_run("mission_list", run_id="mission_run_list")

    items = repository.list_missions("project_001")

    assert len(items) == 1
    assert items[0]["latest_run"]["id"] == "mission_run_list"
    assert items[0]["latest_run"]["status"] == "running"


def test_retry_failed_steps_resets_only_failed_step_and_clears_run_error(tmp_path) -> None:
    repository = _repository(tmp_path)
    repository.create_mission(_plan(), mission_id="mission_retry")
    repository.create_run("mission_retry", run_id="mission_run_retry")
    repository.set_step_status(
        "mission_run_retry",
        "data",
        "failed",
        error_code="DELEGATION_FAILED",
        error_message="temporary failure",
    )
    repository.update_run_status(
        "mission_run_retry",
        "failed",
        error_code="DELEGATION_FAILED",
        error_message="temporary failure",
    )

    reset = repository.retry_failed_steps("mission_run_retry", "data")
    snapshot = repository.get_run_snapshot("mission_run_retry")

    assert reset == ["data"]
    assert snapshot["run"]["status"] == "running"
    assert snapshot["run"]["error_code"] is None
    assert snapshot["steps"]["data"]["status"] == "pending"
    assert snapshot["steps"]["data"]["attempt"] == 2


def test_retry_failed_steps_rejects_unknown_outcome(tmp_path) -> None:
    repository = _repository(tmp_path)
    repository.create_mission(_plan(), mission_id="mission_unknown")
    repository.create_run("mission_unknown", run_id="mission_run_unknown")
    repository.set_step_status(
        "mission_run_unknown",
        "data",
        "failed",
        error_code="MISSION_UNKNOWN_OUTCOME",
        error_message="远端写操作结果未知",
    )
    repository.update_run_status("mission_run_unknown", "failed")

    try:
        repository.retry_failed_steps("mission_run_unknown", "data")
    except RuntimeError as exc:
        assert "unknown outcome" in str(exc)
    else:
        raise AssertionError("unknown outcome must require manual reconciliation")
