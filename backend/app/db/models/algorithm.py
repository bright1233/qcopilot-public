from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Algorithm(Base):
    """Durable algorithm catalog entry.

    Executable code is never stored in the catalog.  The catalog stores the
    reviewed contract and points at a handler that is deployed with QCopilot.
    """

    __tablename__ = "algorithms"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    label: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(64), index=True)
    scenario_tags: Mapped[list[Any]] = mapped_column(JSON, default=list)
    source_type: Mapped[str] = mapped_column(String(32), default="builtin")
    owner_id: Mapped[str] = mapped_column(String(64), default="system", index=True)
    visibility: Mapped[str] = mapped_column(String(32), default="public", index=True)
    current_version: Mapped[str] = mapped_column(String(32), default="v1")
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AlgorithmVersion(Base):
    """Immutable versioned algorithm contract and release state."""

    __tablename__ = "algorithm_versions"

    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    algorithm_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("algorithms.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[str] = mapped_column(String(32))
    definition_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    handler: Mapped[str] = mapped_column(String(255))
    schema_fingerprint: Mapped[str] = mapped_column(String(128), default="")
    validation_status: Mapped[str] = mapped_column(String(32), default="pending")
    validation_result_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    runtime_requirements_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_algorithm_versions_algorithm_version", "algorithm_id", "version", unique=True),
    )


class AlgorithmAuditEvent(Base):
    __tablename__ = "algorithm_audit_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    algorithm_id: Mapped[str] = mapped_column(String(128), index=True)
    version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(32), index=True)
    actor_id: Mapped[str] = mapped_column(String(64), default="system")
    detail_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AlgorithmImportDraft(Base):
    """Non-executable provider discovery snapshot awaiting administrator review."""

    __tablename__ = "algorithm_import_drafts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), index=True)
    source_algorithm_id: Mapped[str] = mapped_column(String(255), index=True)
    provider_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    suggested_name: Mapped[str] = mapped_column(String(128))
    label: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    contract_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    raw_metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    owner_id: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
