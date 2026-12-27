import asyncio
from datetime import UTC, datetime

from sqlalchemy import create_engine

from app.db.base import Base
from app.db.models import Project
from app.mission.events import stream_mission_events
from app.mission.plan import MissionPlan, MissionStep
from app.mission.runtime import MissionRepository


def _repository(tmp_path) -> tuple[MissionRepository, str]:
    url = f"sqlite:///{tmp_path / 'events.db'}"
    Base.metadata.create_all(create_engine(url))
    repository = MissionRepository(url)
    with repository.session_factory() as session:
        session.add(
            Project(
                id="project_001",
                name="Event Test",
                description="",
                status="active",
                updated_at=datetime.now(UTC),
                metadata_json={},
            )
        )
        session.commit()
    plan = MissionPlan(
        mission_goal="事件测试",
        project_id="project_001",
        steps=[
            MissionStep(
                step_id="final",
                step_type="finalize",
                agent_id="review_agent",
                goal="完成",
                output_contract={"type": "final"},
            )
        ],
        budget={"max_tool_calls": 0},
    )
    repository.create_mission(plan, mission_id="mission_001")
    repository.create_run("mission_001", run_id="run_001")
    return repository, "run_001"


def test_mission_event_replay_and_redacted_audit(tmp_path) -> None:
    repository, run_id = _repository(tmp_path)
    repository.record_event(
        run_id,
        "mission.confirmation.requested",
        {
            "actor_id": "user_001",
            "task_id": "task_001",
            "authorization": "Bearer secret-token",
            "api_key": "should-not-persist",
        },
    )
    repository.record_event(run_id, "mission.step.ready", {"step_run_id": "run_001_step_final"})
    events = repository.list_events(run_id)
    assert [item["sequence"] for item in events] == [1, 2, 3]
    assert repository.list_events(run_id, after_sequence=2)[0]["sequence"] == 3
    audit = repository.list_audit_events(run_id)
    assert len(audit) == len(events)
    assert audit[-2]["data"]["authorization"] == "[REDACTED]"
    assert audit[-2]["data"]["api_key"] == "[REDACTED]"


def test_mission_sse_stream_replays_until_terminal(tmp_path) -> None:
    repository, run_id = _repository(tmp_path)
    repository.record_event(run_id, "mission.created", {"task_id": "task_001"})
    repository.record_event(run_id, "mission.step.ready", {"step_run_id": "run_001_step_final"})
    terminal = False

    async def consume() -> list[str]:
        nonlocal terminal
        stream = stream_mission_events(
            repository,
            run_id,
            after_sequence=2,
            poll_interval=0,
            terminal=lambda: terminal,
        )
        first = await anext(stream)
        terminal = True
        second = [item async for item in stream]
        return [first, *second]

    frames = asyncio.run(consume())
    assert len(frames) == 1
    assert "id: 3" in frames[0]
    assert "event: mission.step.ready" in frames[0]
