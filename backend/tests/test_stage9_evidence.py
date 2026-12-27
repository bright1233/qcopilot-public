from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine

from app.db.base import Base
from app.db.models import Mission, MissionRun, Project
from app.mission.evidence import (
    EvidenceRef,
    EvidenceSecurityError,
    MissionEvidenceRegistry,
)


def _setup(tmp_path) -> tuple[MissionEvidenceRegistry, str]:
    url = f"sqlite:///{tmp_path / 'evidence.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    repository = MissionEvidenceRegistry(url)
    with repository.session_factory() as session:
        now = datetime.now(UTC)
        session.add(
            Project(
                id="project_001",
                name="Evidence Test",
                description="",
                status="active",
                updated_at=now,
                metadata_json={},
            )
        )
        session.add(
            Mission(
                id="mission_evidence",
                project_id="project_001",
                title="Evidence",
                goal="Evidence",
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            MissionRun(
                id="run_evidence",
                mission_id="mission_evidence",
                status="running",
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
    return repository, "run_evidence"


def _ref(project_id: str = "project_001") -> EvidenceRef:
    return EvidenceRef(
        source_type="data_query",
        source_id="result_001",
        project_id=project_id,
        mission_run_id="run_evidence",
        locator="/api/v1/query-results/result_001",
    )


def test_evidence_registry_requires_valid_scoped_source(tmp_path) -> None:
    repository, run_id = _setup(tmp_path)
    record = repository.save_evidence(run_id, _ref(), summary="真实查询结果")
    assert record.validity == "valid"
    assert len(repository.list_evidence(run_id, project_id="project_001")) == 1
    with pytest.raises(EvidenceSecurityError):
        repository.save_evidence(run_id, _ref("project_002"), summary="越权")


def test_decision_and_conflict_are_explicit_and_auditable(tmp_path) -> None:
    repository, run_id = _setup(tmp_path)
    decision = repository.save_decision(
        run_id,
        decision_type="branch",
        decision="run_gis",
        reason_summary="risk_count > 0",
        source_refs=[_ref()],
        made_by="supervisor",
    )
    assert decision.made_by == "supervisor"
    conflict = repository.save_conflict(
        run_id,
        source_a=_ref(),
        source_b=_ref().model_copy(update={"source_type": "mcp_execution", "source_id": "mcp_001"}),
        conflict_type="numeric_mismatch",
    )
    assert conflict.status == "open"
    with pytest.raises(EvidenceSecurityError):
        repository.save_decision(
            run_id,
            decision_type="approval",
            decision="approved",
            reason_summary="来自模型文本",
            source_refs=[_ref()],
            made_by="user",
        )
