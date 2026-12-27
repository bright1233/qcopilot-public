from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.models import (
    Mission,
    MissionArtifact,
    MissionConflict,
    MissionDecision,
    MissionEvidence,
    MissionRun,
)


class EvidenceSecurityError(ValueError):
    """Raised when evidence provenance or decision authority is invalid."""


EvidenceSourceType = Literal[
    "project_metadata",
    "data_query",
    "rag_citation",
    "workflow_artifact",
    "mcp_execution",
    "report_artifact",
    "user_manual",
]


class EvidenceRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_type: EvidenceSourceType
    source_id: str = Field(min_length=1, max_length=255)
    project_id: str = Field(min_length=1, max_length=64)
    mission_run_id: str = Field(min_length=1, max_length=96)
    locator: str | None = None
    source_version: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvidenceRecord(BaseModel):
    id: str
    ref: EvidenceRef
    summary: str
    validity: Literal["valid", "invalid", "unknown"] = "valid"


class DecisionRecord(BaseModel):
    id: str
    mission_run_id: str
    decision_type: str
    decision: str
    reason_summary: str
    source_refs: list[EvidenceRef]
    made_by: Literal["user", "supervisor", "agent", "policy"]
    made_by_user_id: str | None = None


class ConflictRecord(BaseModel):
    id: str
    mission_run_id: str
    project_id: str
    source_a: EvidenceRef
    source_b: EvidenceRef
    conflict_type: str
    resolution: str | None = None
    resolved_by: str | None = None
    status: Literal["open", "resolved"] = "open"


class MissionEvidenceRegistry:
    def __init__(self, database_url: str) -> None:
        self.engine = create_engine(database_url, pool_pre_ping=True)
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    def save_evidence(
        self, mission_run_id: str, ref: EvidenceRef, *, summary: str, validity: str = "valid"
    ) -> EvidenceRecord:
        self._check_ref(mission_run_id, ref)
        with self.session_factory() as session:
            self._assert_run_project(session, mission_run_id, ref.project_id)
            existing = session.scalar(
                select(MissionEvidence).where(
                    MissionEvidence.mission_run_id == mission_run_id,
                    MissionEvidence.source_type == ref.source_type,
                    MissionEvidence.source_ref == ref.source_id,
                )
            )
            if existing is None:
                existing = MissionEvidence(
                    id=f"mission_evidence_{uuid4().hex[:24]}",
                    mission_run_id=mission_run_id,
                    project_id=ref.project_id,
                    source_type=ref.source_type,
                    source_ref=ref.source_id,
                    summary=summary,
                    metadata_json={"ref": ref.model_dump(mode="json")},
                    validity=validity,
                    created_at=datetime.now(UTC),
                )
                session.add(existing)
            session.commit()
            return EvidenceRecord(
                id=existing.id,
                ref=ref,
                summary=existing.summary,
                validity=existing.validity,
            )

    def list_evidence(self, mission_run_id: str, *, project_id: str) -> list[EvidenceRecord]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(MissionEvidence)
                .where(
                    MissionEvidence.mission_run_id == mission_run_id,
                    MissionEvidence.project_id == project_id,
                )
                .order_by(MissionEvidence.created_at)
            ).all()
            if not rows:
                self._assert_no_cross_project_evidence(session, mission_run_id, project_id)
            return [self._evidence_record(row) for row in rows]

    def list_decisions(self, mission_run_id: str, *, project_id: str) -> list[DecisionRecord]:
        with self.session_factory() as session:
            self._assert_run_project(session, mission_run_id, project_id)
            rows = session.scalars(
                select(MissionDecision)
                .where(MissionDecision.mission_run_id == mission_run_id)
                .order_by(MissionDecision.created_at, MissionDecision.id)
            ).all()
            return [
                DecisionRecord(
                    id=row.id,
                    mission_run_id=row.mission_run_id,
                    decision_type=row.decision_type,
                    decision=row.decision,
                    reason_summary=row.reason_summary,
                    source_refs=[
                        EvidenceRef.model_validate(item) for item in row.source_refs_json or []
                    ],
                    made_by=row.made_by,
                    made_by_user_id=row.made_by_user_id,
                )
                for row in rows
            ]

    def list_conflicts(self, mission_run_id: str, *, project_id: str) -> list[ConflictRecord]:
        with self.session_factory() as session:
            self._assert_run_project(session, mission_run_id, project_id)
            rows = session.scalars(
                select(MissionConflict)
                .where(
                    MissionConflict.mission_run_id == mission_run_id,
                    MissionConflict.project_id == project_id,
                )
                .order_by(MissionConflict.created_at, MissionConflict.id)
            ).all()
            return [
                ConflictRecord(
                    id=row.id,
                    mission_run_id=row.mission_run_id,
                    project_id=row.project_id,
                    source_a=EvidenceRef.model_validate(row.source_a_json),
                    source_b=EvidenceRef.model_validate(row.source_b_json),
                    conflict_type=row.conflict_type,
                    resolution=row.resolution,
                    resolved_by=row.resolved_by,
                    status=row.status,
                )
                for row in rows
            ]

    def list_artifacts(self, mission_run_id: str, *, project_id: str) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            self._assert_run_project(session, mission_run_id, project_id)
            rows = session.scalars(
                select(MissionArtifact)
                .where(
                    MissionArtifact.mission_run_id == mission_run_id,
                    MissionArtifact.project_id == project_id,
                )
                .order_by(MissionArtifact.created_at, MissionArtifact.id)
            ).all()
            return [
                {
                    "id": row.id,
                    "mission_run_id": row.mission_run_id,
                    "project_id": row.project_id,
                    "artifact_type": row.artifact_type,
                    "artifact_ref": row.artifact_ref_json,
                    "source_runtime": row.source_runtime,
                    "source_run_id": row.source_run_id,
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            ]

    def save_decision(
        self,
        mission_run_id: str,
        *,
        decision_type: str,
        decision: str,
        reason_summary: str,
        source_refs: list[EvidenceRef],
        made_by: str,
        authenticated_user_id: str | None = None,
    ) -> DecisionRecord:
        if made_by not in {"user", "supervisor", "agent", "policy"}:
            raise EvidenceSecurityError("unknown decision authority")
        if made_by == "user" and not authenticated_user_id:
            raise EvidenceSecurityError("user decision requires authenticated user action")
        for ref in source_refs:
            self._check_ref(mission_run_id, ref)
        with self.session_factory() as session:
            for ref in source_refs:
                self._assert_run_project(session, mission_run_id, ref.project_id)
            row = MissionDecision(
                id=f"mission_decision_{uuid4().hex[:24]}",
                mission_run_id=mission_run_id,
                decision_type=decision_type,
                decision=decision,
                reason_summary=reason_summary,
                source_refs_json=[ref.model_dump(mode="json") for ref in source_refs],
                made_by=made_by,
                made_by_user_id=authenticated_user_id,
                created_at=datetime.now(UTC),
            )
            session.add(row)
            session.commit()
            return DecisionRecord(
                id=row.id,
                mission_run_id=mission_run_id,
                decision_type=decision_type,
                decision=decision,
                reason_summary=reason_summary,
                source_refs=source_refs,
                made_by=made_by,
                made_by_user_id=authenticated_user_id,
            )

    def save_conflict(
        self,
        mission_run_id: str,
        *,
        source_a: EvidenceRef,
        source_b: EvidenceRef,
        conflict_type: str,
    ) -> ConflictRecord:
        self._check_ref(mission_run_id, source_a)
        self._check_ref(mission_run_id, source_b)
        if source_a.project_id != source_b.project_id:
            raise EvidenceSecurityError("conflict sources belong to different projects")
        with self.session_factory() as session:
            self._assert_run_project(session, mission_run_id, source_a.project_id)
            row = MissionConflict(
                id=f"mission_conflict_{uuid4().hex[:24]}",
                mission_run_id=mission_run_id,
                project_id=source_a.project_id,
                source_a_json=source_a.model_dump(mode="json"),
                source_b_json=source_b.model_dump(mode="json"),
                conflict_type=conflict_type,
                status="open",
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
            session.add(row)
            session.commit()
            return ConflictRecord(
                id=row.id,
                mission_run_id=mission_run_id,
                project_id=source_a.project_id,
                source_a=source_a,
                source_b=source_b,
                conflict_type=conflict_type,
            )

    def _check_ref(self, mission_run_id: str, ref: EvidenceRef) -> None:
        if ref.mission_run_id != mission_run_id:
            raise EvidenceSecurityError("evidence belongs to another Mission run")

    @staticmethod
    def _assert_run_project(session, mission_run_id: str, project_id: str) -> None:
        row = session.scalar(
            select(MissionRun).where(MissionRun.id == mission_run_id)
        )
        if row is None:
            raise EvidenceSecurityError("Mission run does not exist")
        mission = session.get(Mission, row.mission_id)
        if mission is None or mission.project_id != project_id:
            raise EvidenceSecurityError("evidence project scope does not match Mission")

    @staticmethod
    def _assert_no_cross_project_evidence(session, mission_run_id: str, project_id: str) -> None:
        any_row = session.scalar(
            select(MissionEvidence).where(MissionEvidence.mission_run_id == mission_run_id)
        )
        if any_row is not None and any_row.project_id != project_id:
            raise EvidenceSecurityError("cross-project evidence access denied")

    @staticmethod
    def _evidence_record(row: MissionEvidence) -> EvidenceRecord:
        ref = EvidenceRef.model_validate((row.metadata_json or {}).get("ref", {}))
        return EvidenceRecord(id=row.id, ref=ref, summary=row.summary, validity=row.validity)
