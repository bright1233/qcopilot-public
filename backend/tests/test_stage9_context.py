from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine

from app.db.base import Base
from app.db.models import Project
from app.mission.context import (
    ContextRef,
    ContextSecurityError,
    MissionContextRepository,
    SharedMissionContext,
)


def test_context_requires_project_scoped_source_refs() -> None:
    context = SharedMissionContext(project_id="project_001", mission_run_id="run_001")
    source = ContextRef(
        ref_type="query_result",
        ref_id="result_001",
        project_id="project_001",
        mission_run_id="run_001",
    )
    context.add_fact("sample_count", 3, source)
    assert context.get("sample_count").value == {"value": 3}
    assert context.get("sample_count").source_ref == source

    with pytest.raises(ContextSecurityError):
        context.add_fact(
            "cross_project",
            1,
            source.model_copy(update={"project_id": "project_002"}),
        )


def test_context_rejects_chain_of_thought_and_raw_chat_payloads() -> None:
    context = SharedMissionContext(project_id="project_001", mission_run_id="run_001")
    source = ContextRef(
        ref_type="manual",
        ref_id="manual_001",
        project_id="project_001",
        mission_run_id="run_001",
    )
    with pytest.raises(ContextSecurityError):
        context.add_structured(
            "private_reasoning",
            "bad",
            {"chain_of_thought": "secret"},
            source,
        )


def test_context_repository_persists_and_enforces_scope(tmp_path) -> None:
    url = f"sqlite:///{tmp_path / 'context.db'}"
    Base.metadata.create_all(create_engine(url))
    with MissionContextRepository(url).session_factory() as session:
        session.add(
            Project(
                id="project_001",
                name="Context Test",
                description="",
                status="active",
                updated_at=datetime.now(UTC),
                metadata_json={},
            )
        )
        session.commit()
    repository = MissionContextRepository(url)
    context = SharedMissionContext(project_id="project_001", mission_run_id="run_001")
    context.add_fact(
        "risk_count",
        2,
        ContextRef(
            ref_type="query_result",
            ref_id="result_002",
            project_id="project_001",
            mission_run_id="run_001",
        ),
    )
    repository.save(context)
    assert repository.list("run_001", project_id="project_001")[0].key == "risk_count"
    with pytest.raises(ContextSecurityError):
        repository.list("run_001", project_id="project_002")
