from datetime import UTC, datetime

from sqlalchemy import create_engine

from app.db.base import Base
from app.db.models import Project
from app.mission.context import ContextRef, MissionContextRepository, SharedMissionContext
from app.mission.evidence import EvidenceRef, MissionEvidenceRegistry
from app.mission.plan import MissionPlan, MissionStep
from app.mission.runtime import MissionRepository


def _repository(tmp_path) -> MissionRepository:
    database_url = f"sqlite:///{tmp_path / 'mission-evidence.db'}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    repository = MissionRepository(database_url)
    with repository.session_factory() as session:
        session.add(
            Project(
                id="project_evidence",
                name="Evidence project",
                description="",
                status="active",
                updated_at=datetime.now(UTC),
                metadata_json={},
            )
        )
        session.commit()
    plan = MissionPlan(
        mission_goal="检查受控证据",
        project_id="project_evidence",
        steps=[
            MissionStep(
                step_id="data",
                step_type="data",
                agent_id="data_agent",
                goal="读取数据",
                allowed_tools=["data.query"],
                output_contract={"type": "DataEvidence"},
            )
        ],
        budget={"max_tool_calls": 2},
    )
    repository.create_mission(plan, mission_id="mission_evidence")
    repository.create_run("mission_evidence", run_id="mission_run_evidence")
    return repository


def test_evidence_panel_sources_are_durable_and_project_scoped(tmp_path) -> None:
    repository = _repository(tmp_path)
    run_id = "mission_run_evidence"
    project_id = "project_evidence"
    context = SharedMissionContext(project_id=project_id, mission_run_id=run_id)
    context.add_fact(
        "data.fact.count",
        2,
        ContextRef(
            ref_type="data_result",
            ref_id="result_1",
            project_id=project_id,
            mission_run_id=run_id,
        ),
    )
    MissionContextRepository(repository.database_url).save(context)
    registry = MissionEvidenceRegistry(repository.database_url)
    ref = EvidenceRef(
        source_type="data_query",
        source_id="result_1",
        project_id=project_id,
        mission_run_id=run_id,
    )
    registry.save_evidence(run_id, ref, summary="真实查询结果")
    registry.save_decision(
        run_id,
        decision_type="test",
        decision="continue",
        reason_summary="来源有效",
        source_refs=[ref],
        made_by="policy",
    )

    items = MissionContextRepository(repository.database_url).list(run_id, project_id=project_id)
    assert [item.key for item in items] == ["data.fact.count"]
    assert len(registry.list_evidence(run_id, project_id=project_id)) == 1
    assert len(registry.list_decisions(run_id, project_id=project_id)) == 1
    assert registry.list_conflicts(run_id, project_id=project_id) == []
    assert registry.list_artifacts(run_id, project_id=project_id) == []
