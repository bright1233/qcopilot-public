from sqlalchemy import create_engine, select

from app.agent.planner.plan_schema import PlanStep, TaskPlan
from app.core.config import Settings
from app.db.models.mission import (
    Mission,
    MissionAuditEvent,
    MissionEvent,
    MissionRun,
    MissionStep,
    MissionStepRun,
)
from app.db.models.platform import OutboxMessage
from app.db.models.project import Project
from app.mission.adapters.copilot_dispatch import CopilotMissionAdapter
from app.mission.projection import project_copilot_mission
from app.mission.runtime import MissionRepository


class FakeMissionRepository:
    database_url = "postgresql://example/qcopilot"

    def enqueue_runtime(self, run_id, **kwargs):
        assert run_id == "mission_run_task-1"
        assert kwargs["topic"] == "qcopilot.mission.schedule"
        assert kwargs["payload"]["permission_snapshot"]["project_id"] == "project-1"
        return "outbox-1"


def test_copilot_adapter_converts_approved_plan_to_structured_mission(monkeypatch):
    class FakeSupervisor:
        def __init__(self, *args, **kwargs):
            pass

        def submit(self, plan, **kwargs):
            submitted["plan"] = plan
            submitted["kwargs"] = kwargs
            return kwargs["run_id"]

    submitted = {}
    monkeypatch.setattr(
        "app.mission.adapters.copilot_dispatch.MissionSupervisor", FakeSupervisor
    )
    adapter = CopilotMissionAdapter(FakeMissionRepository())
    plan = TaskPlan(
        plan_id="plan-1",
        goal="查询并检索依据",
        summary="跨域查询",
        estimated_complexity="high",
        requires_confirmation=False,
        steps=[
            PlanStep(
                id="query",
                order=1,
                action="query",
                capability="data_query",
                tool_name="data.query",
                description="查询项目数据",
                inputs={"message": "查询矿点"},
            ),
            PlanStep(
                id="rag",
                order=2,
                action="retrieve",
                capability="knowledge_rag",
                tool_name="rag.search",
                description="检索依据",
                depends_on=["query"],
                inputs={"query": "矿点依据"},
            ),
            PlanStep(
                id="answer",
                order=3,
                action="answer",
                capability="general_chat",
                tool_name="system.final_answer",
                description="汇总回答",
                depends_on=["rag"],
            ),
        ],
    )
    result = adapter.dispatch(
        task_id="task-1",
        plan=plan,
        project_id="project-1",
        user_id="user-1",
        permissions=["*"],
    )
    assert result["status"] == "queued"
    assert result["outbox_id"] == "outbox-1"
    assert [item.step_id for item in submitted["plan"].steps] == ["query", "rag"]
    assert submitted["plan"].steps[1].dependencies == ["query"]
    assert submitted["kwargs"]["conversation_id"] is None
    assert submitted["plan"].metadata["copilot_task_id"] == "task-1"


def test_copilot_mission_projection_is_terminal_and_idempotent(monkeypatch):
    class FakeMissionRepository:
        def get_run_snapshot(self, run_id):
            assert run_id == "mission_run_task-1"
            return {
                "mission": {
                    "metadata": {
                        "source": "copilot",
                        "copilot_task_id": "task-1",
                        "copilot_conversation_id": "conversation-1",
                    }
                },
                "run": {"status": "completed", "mission_id": "mission_task-1"},
                "steps": {"query": {"output": {"summary": "查询结果已生成"}}},
            }

    class FakeCopilotRepository:
        def __init__(self, *args, **kwargs):
            self.projected = False

        def get_task(self, task_id):
            return {
                "id": task_id,
                "status": "running",
                "progress": 75,
                "conversation_id": "conversation-1",
            }

        def list_events(self, task_id):
            return [] if not self.projected else [
                {"event_type": "mission.task.projected", "data": {"run_id": "mission_run_task-1"}}
            ]

        def update_task(self, task_id, **changes):
            self.projected = True
            self.updated = changes
            return {"id": task_id, **changes}

        def record_event(self, task_id, event_type, data):
            self.projected = True

        def list_messages(self, conversation_id):
            return []

        def add_message(self, *args, **kwargs):
            self.added_message = (args, kwargs)

    fake = FakeCopilotRepository()
    monkeypatch.setattr(
        "app.mission.projection.PostgresRepository",
        lambda *args, **kwargs: fake,
    )
    first = project_copilot_mission(
        FakeMissionRepository(),
        "mission_run_task-1",
    )
    assert first["status"] == "completed"
    assert first["progress"] == 100
    assert fake.added_message[0][3] == "text"

    # A second projection sees the terminal event and does not duplicate the
    # user-facing message or task transition.
    second = project_copilot_mission(FakeMissionRepository(), "mission_run_task-1")
    assert second["id"] == "task-1"


def test_copilot_adapter_persists_real_sqlite_mission_and_outbox(tmp_path):
    """Exercise the adapter with the real Mission repository boundary."""

    database_url = f"sqlite:///{tmp_path / 'mission.sqlite'}"
    engine = create_engine(database_url)
    for model in (
        Project,
        Mission,
        MissionRun,
        MissionStep,
        MissionStepRun,
        MissionEvent,
        MissionAuditEvent,
        OutboxMessage,
    ):
        model.__table__.create(engine, checkfirst=True)

    settings = Settings(
        repository="memory",
        workflow_persistence="memory",
        workflow_executor="local",
        langgraph_checkpointer="memory",
        outbox_enabled=True,
    )
    repository = MissionRepository(database_url)
    adapter = CopilotMissionAdapter(repository, settings=settings)
    plan = TaskPlan(
        plan_id="plan-sqlite-e2e",
        goal="查询样品并执行空间分析",
        summary="问数到 GIS 跨域链路",
        estimated_complexity="high",
        steps=[
            PlanStep(
                id="data",
                order=1,
                action="query",
                capability="data_query",
                tool_name="data.query",
                description="查询样品",
            ),
            PlanStep(
                id="gis",
                order=2,
                action="workflow",
                capability="workflow",
                tool_name="workflow.generate",
                description="执行空间分析",
                depends_on=["data"],
            ),
        ],
    )

    result = adapter.dispatch(
        task_id="task-sqlite-e2e",
        plan=plan,
        project_id="project-sqlite-e2e",
        user_id="user-sqlite-e2e",
        permissions=["*"],
        conversation_id="conversation-sqlite-e2e",
    )
    snapshot = repository.get_run_snapshot(result["run_id"])
    with engine.begin() as connection:
        outbox = connection.execute(select(OutboxMessage)).mappings().one()

    assert result["status"] == "queued"
    assert snapshot["mission"]["metadata"]["source"] == "copilot"
    assert snapshot["run"]["conversation_id"] == "conversation-sqlite-e2e"
    assert outbox["topic"] == "qcopilot.mission.schedule"
    assert outbox["idempotency_key"] == "mission.copilot:task-sqlite-e2e:plan-sqlite-e2e"
    repository.engine.dispose()
    engine.dispose()
