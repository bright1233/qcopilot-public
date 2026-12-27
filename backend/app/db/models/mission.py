from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Mission(Base):
    __tablename__ = "missions"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id"), index=True)
    organization_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    owner_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    goal: Mapped[str] = mapped_column(Text, default="")
    mission_type: Mapped[str] = mapped_column(String(64), default="mission")
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_missions_project_status", "project_id", "status"),)


class MissionRun(Base):
    __tablename__ = "mission_runs"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_id: Mapped[str] = mapped_column(String(96), ForeignKey("missions.id"), index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="planning", index=True)
    plan_version: Mapped[int] = mapped_column(Integer, default=1)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_step_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    budget_policy_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    permission_snapshot_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    runtime_input_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_mission_runs_mission_status", "mission_id", "status"),)


class MissionStep(Base):
    __tablename__ = "mission_steps"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_id: Mapped[str] = mapped_column(String(96), ForeignKey("missions.id"), index=True)
    step_key: Mapped[str] = mapped_column(String(96))
    step_type: Mapped[str] = mapped_column(String(32))
    agent_id: Mapped[str] = mapped_column(String(64))
    goal: Mapped[str] = mapped_column(Text, default="")
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    dependencies_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    allowed_tools_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    input_refs_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    output_contract_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    evidence_policy_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    budget_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    confirmation_policy_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    condition_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    optional: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("mission_id", "step_key", name="uq_mission_steps_mission_step_key"),
        Index("ix_mission_steps_mission_order", "mission_id", "order_index"),
    )


class MissionStepRun(Base):
    __tablename__ = "mission_step_runs"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    step_id: Mapped[str] = mapped_column(String(96), ForeignKey("mission_steps.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    plan_version: Mapped[int] = mapped_column(Integer, default=1)
    delegation_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    input_refs_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    output_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint(
            "mission_run_id", "step_id", "attempt", name="uq_mission_step_runs_attempt"
        ),
    )


class MissionDelegation(Base):
    __tablename__ = "mission_delegations"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    step_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_step_runs.id"), index=True
    )
    step_id: Mapped[str] = mapped_column(String(96), ForeignKey("mission_steps.id"), index=True)
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    goal: Mapped[str] = mapped_column(Text, default="")
    input_refs_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    allowed_tool_ids_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    expected_output_schema_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    evidence_requirements_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    artifact_requirements_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    permission_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    budget_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=300)
    retry_policy_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    result_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("step_run_id", "attempt", name="uq_mission_delegations_step_attempt"),
    )


class MissionContextItem(Base):
    __tablename__ = "mission_context_items"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id"), index=True)
    item_type: Mapped[str] = mapped_column(String(48), index=True)
    item_key: Mapped[str] = mapped_column(String(128))
    summary: Mapped[str] = mapped_column(Text, default="")
    value_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source_ref_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("mission_run_id", "item_key", name="uq_mission_context_run_item_key"),
    )


class MissionEvidence(Base):
    __tablename__ = "mission_evidence"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id"), index=True)
    source_type: Mapped[str] = mapped_column(String(64))
    source_ref: Mapped[str] = mapped_column(String(255))
    summary: Mapped[str] = mapped_column(Text, default="")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    validity: Mapped[str] = mapped_column(String(32), default="valid")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint(
            "mission_run_id", "source_type", "source_ref", name="uq_mission_evidence_ref"
        ),
    )


class MissionDecision(Base):
    __tablename__ = "mission_decisions"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    decision_type: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(Text, default="")
    reason_summary: Mapped[str] = mapped_column(Text, default="")
    source_refs_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    made_by: Mapped[str] = mapped_column(String(32), default="supervisor")
    made_by_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MissionConflict(Base):
    __tablename__ = "mission_conflicts"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id"), index=True)
    source_a_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source_b_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    conflict_type: Mapped[str] = mapped_column(String(64))
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resolved_by_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MissionArtifact(Base):
    __tablename__ = "mission_artifacts"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    project_id: Mapped[str] = mapped_column(String(64), ForeignKey("projects.id"), index=True)
    artifact_type: Mapped[str] = mapped_column(String(64))
    artifact_ref_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source_runtime: Mapped[str] = mapped_column(String(32), default="mission")
    source_run_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MissionConfirmation(Base):
    __tablename__ = "mission_confirmations"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    step_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    confirmation_type: Mapped[str] = mapped_column(String(64), default="mission")
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)


class MissionEvent(Base):
    __tablename__ = "mission_events"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    sequence: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(96))
    data_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("uq_mission_events_run_sequence", "mission_run_id", "sequence", unique=True),
    )


class MissionCostRecord(Base):
    __tablename__ = "mission_cost_records"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    step_run_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    delegation_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    agent_id: Mapped[str] = mapped_column(String(64), default="supervisor")
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    llm_call: Mapped[bool] = mapped_column(Boolean, default=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    tool_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    execution_count: Mapped[int] = mapped_column(Integer, default=0)
    workflow_runs: Mapped[int] = mapped_column(Integer, default=0)
    mcp_executions: Mapped[int] = mapped_column(Integer, default=0)
    report_runs: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MissionAuditEvent(Base):
    __tablename__ = "mission_audit_events"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mission_run_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("mission_runs.id"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(96), index=True)
    actor_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    step_run_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    delegation_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    data_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_mission_audit_run_created", "mission_run_id", "created_at"),)
