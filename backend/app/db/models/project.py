from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

from ._base import PgVectorType


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="active")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)


class ProjectMember(Base):
    __tablename__ = "project_members"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(64), default="member")


class MemoryRecord(Base):
    """Durable, project-scoped Agent memory with explicit provenance."""

    __tablename__ = "memory_records"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True)
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    memory_type: Mapped[str] = mapped_column(String(32), index=True)
    category: Mapped[str] = mapped_column(String(32), index=True)
    content: Mapped[str] = mapped_column(Text)
    source_refs_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    # Memory v2 fields.  Defaults preserve compatibility with records created
    # by the original CRUD API while making scope and provenance explicit.
    scope_type: Mapped[str] = mapped_column(String(32), default="user", index=True)
    visibility: Mapped[str] = mapped_column(String(32), default="private", index=True)
    memory_key: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    normalized_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    source_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    confidence_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sensitivity: Mapped[str] = mapped_column(String(32), default="normal", index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    supersedes_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    dedupe_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    policy_version: Mapped[str] = mapped_column(String(64), default="memory-policy-v1")
    embedding_status: Mapped[str] = mapped_column(String(32), default="disabled", index=True)
    embedding_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    embedding_dimension: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding_json: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    # The JSON copy keeps SQLite/dev tooling portable. PostgreSQL deployments
    # use this native pgvector column for indexed cosine search.
    embedding_v2: Mapped[list[float] | None] = mapped_column(
        PgVectorType(1024), nullable=True
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "scope_type IN ('user', 'project')",
            name="ck_memory_records_scope_type",
        ),
        CheckConstraint(
            "(scope_type = 'user' AND visibility = 'private') OR "
            "(scope_type = 'project' AND visibility = 'project')",
            name="ck_memory_records_scope_visibility",
        ),
        CheckConstraint(
            "sensitivity IN ('normal', 'personal', 'secret')",
            name="ck_memory_records_sensitivity",
        ),
        Index("ix_memory_records_project_session", "project_id", "session_id"),
        Index("ix_memory_records_project_status", "project_id", "status"),
        Index(
            "ix_memory_records_scope_key",
            "project_id",
            "scope_type",
            "memory_key",
            "status",
        ),
        Index("ix_memory_records_expiry", "status", "expires_at"),
    )


class ConversationSummary(Base):
    """Versioned summaries of an append-only conversation transcript."""

    __tablename__ = "conversation_summaries"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True)
    conversation_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    covered_message_sequence: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    source_message_ids_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    policy_version: Mapped[str] = mapped_column(String(64), default="memory-policy-v1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "ix_conversation_summaries_conversation_version",
            "conversation_id",
            "version",
            unique=True,
        ),
    )


class MemoryCandidate(Base):
    """A proposed memory awaiting policy checks or human confirmation."""

    __tablename__ = "memory_candidates"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    memory_key: Mapped[str] = mapped_column(String(160), index=True)
    content: Mapped[str] = mapped_column(Text)
    normalized_content: Mapped[str] = mapped_column(Text)
    suggested_scope: Mapped[str] = mapped_column(String(32), default="user")
    suggested_visibility: Mapped[str] = mapped_column(String(32), default="private")
    category: Mapped[str] = mapped_column(String(32), default="fact")
    evidence_refs_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sensitivity: Mapped[str] = mapped_column(String(32), default="normal")
    dedupe_hash: Mapped[str] = mapped_column(String(64), index=True)
    extractor_version: Mapped[str] = mapped_column(String(64), default="rules-v1")
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    decision_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_memory_candidates_scope_status", "project_id", "user_id", "status"),
        Index("ix_memory_candidates_dedupe_status", "dedupe_hash", "status"),
        Index(
            "uq_memory_candidates_active_dedupe",
            "dedupe_hash",
            unique=True,
            postgresql_where=text("status IN ('pending', 'approved')"),
            sqlite_where=text("status IN ('pending', 'approved')"),
        ),
    )


class MemoryAuditEvent(Base):
    """Non-content audit row for memory reads and mutations."""

    __tablename__ = "memory_audit_events"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    memory_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    candidate_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    decision: Mapped[str] = mapped_column(String(32), default="allowed")
    policy_version: Mapped[str] = mapped_column(String(64), default="memory-policy-v1")
    digest: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
