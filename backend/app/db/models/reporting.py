from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # ``name`` and ``progress`` are retained for the Stage 1/2 API contract.
    name: Mapped[str] = mapped_column(String(255), default="")
    project_id: Mapped[str] = mapped_column(String(64), index=True, default="project_001")
    report_type: Mapped[str] = mapped_column(String(64), index=True, default="custom")
    template_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    template_version: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReportType(Base):
    __tablename__ = "report_types"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    required_sections_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    optional_sections_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    required_source_categories_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    required_validators_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    default_template_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_priority_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReportTemplate(Base):
    __tablename__ = "report_templates"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    organization_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    report_type: Mapped[str] = mapped_column(String(64), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    scope_type: Mapped[str] = mapped_column(String(32), default="system", index=True)
    current_version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReportTemplateVersion(Base):
    __tablename__ = "report_template_versions"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    template_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("report_templates.id"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    source_file_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    definition_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    style_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    __table_args__ = (
        Index(
            "ix_report_template_versions_template_version",
            "template_id",
            "version",
            unique=True,
        ),
    )


class ReportTemplateAsset(Base):
    __tablename__ = "report_template_assets"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    template_version_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("report_template_versions.id"), index=True
    )
    asset_type: Mapped[str] = mapped_column(String(32))
    file_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    artifact_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    storage_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    checksum: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReportVersion(Base):
    __tablename__ = "report_versions"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_id: Mapped[str] = mapped_column(String(64), ForeignKey("reports.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    template_version: Mapped[int] = mapped_column(Integer)
    plan_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    content_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    source_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    provenance_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)

    __table_args__ = (
        Index("ix_report_versions_report_version", "report_id", "version", unique=True),
    )


class ReportRun(Base):
    __tablename__ = "report_runs"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_id: Mapped[str] = mapped_column(String(64), ForeignKey("reports.id"), index=True)
    report_version: Mapped[int] = mapped_column(Integer)
    report_version_id: Mapped[str | None] = mapped_column(
        String(96), ForeignKey("report_versions.id"), nullable=True, index=True
    )
    project_id: Mapped[str] = mapped_column(String(64), index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    progress: Mapped[float] = mapped_column(Float, default=0)
    current_stage: Mapped[str] = mapped_column(String(64), default="pending")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    input_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    output_artifacts_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    pause_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    worker_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReportSection(Base):
    __tablename__ = "report_sections"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_version_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("report_versions.id"), index=True
    )
    section_key: Mapped[str] = mapped_column(String(128))
    parent_section_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    title: Mapped[str] = mapped_column(String(512))
    level: Mapped[int] = mapped_column(Integer, default=1)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    generation_mode: Mapped[str] = mapped_column(String(32), default="generated")
    required_sources_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    required_artifacts_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    required_tables_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    content_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    content_text: Mapped[str] = mapped_column(Text, default="")
    manual_override: Mapped[bool] = mapped_column(Boolean, default=False)
    validation_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    __table_args__ = (
        Index("ix_report_sections_version_key", "report_version_id", "section_key", unique=True),
    )


class ReportSectionRun(Base):
    __tablename__ = "report_section_runs"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_run_id: Mapped[str] = mapped_column(String(96), ForeignKey("report_runs.id"), index=True)
    report_section_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("report_sections.id"), index=True
    )
    section_key: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    progress: Mapped[float] = mapped_column(Float, default=0)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    input_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    output_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    worker_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)

    __table_args__ = (
        Index(
            "ix_report_section_runs_run_section_attempt",
            "report_run_id",
            "section_key",
            "attempt",
            unique=True,
        ),
    )


class ReportFact(Base):
    __tablename__ = "report_facts"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_version_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("report_versions.id"), index=True
    )
    section_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    fact_key: Mapped[str] = mapped_column(String(255), index=True)
    value_json: Mapped[Any] = mapped_column(JSON)
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    value_type: Mapped[str] = mapped_column(String(64))
    source_type: Mapped[str] = mapped_column(String(64), index=True)
    source_ref_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    confidence_class: Mapped[str] = mapped_column(String(32), default="verified")
    validated: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    validation_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReportClaim(Base):
    __tablename__ = "report_claims"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_version_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("report_versions.id"), index=True
    )
    section_id: Mapped[str] = mapped_column(String(96), index=True)
    claim_type: Mapped[str] = mapped_column(String(32), index=True)
    text: Mapped[str] = mapped_column(Text)
    source_refs_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    validation_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    validation_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReportCitation(Base):
    __tablename__ = "report_citations"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_version_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("report_versions.id"), index=True
    )
    section_id: Mapped[str] = mapped_column(String(96), index=True)
    citation_id: Mapped[str] = mapped_column(String(128), index=True)
    document_id: Mapped[str] = mapped_column(String(128))
    document_title: Mapped[str] = mapped_column(String(512))
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chunk_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    evidence_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReportFigure(Base):
    __tablename__ = "report_figures"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_version_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("report_versions.id"), index=True
    )
    figure_key: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(512), default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    source_type: Mapped[str] = mapped_column(String(64))
    source_artifact_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    source_file_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    image_artifact_id: Mapped[str] = mapped_column(String(96))
    section_key: Mapped[str] = mapped_column(String(128), index=True)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    width: Mapped[float | None] = mapped_column(Float, nullable=True)
    height: Mapped[float | None] = mapped_column(Float, nullable=True)
    provenance_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class ReportTable(Base):
    __tablename__ = "report_tables"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_version_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("report_versions.id"), index=True
    )
    table_key: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(512), default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    columns_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    rows_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    source_refs_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    section_key: Mapped[str] = mapped_column(String(128), index=True)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    validation_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class ReportArtifact(Base):
    __tablename__ = "report_artifacts"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_run_id: Mapped[str] = mapped_column(String(96), ForeignKey("report_runs.id"), index=True)
    report_version_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("report_versions.id"), index=True
    )
    artifact_id: Mapped[str] = mapped_column(String(96), index=True)
    artifact_type: Mapped[str] = mapped_column(String(64))
    format: Mapped[str] = mapped_column(String(32))
    storage_uri: Mapped[str] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(32), default="healthy", index=True)
    temporary: Mapped[bool] = mapped_column(Boolean, default=False)
    provenance_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReportEvent(Base):
    __tablename__ = "report_events"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    report_run_id: Mapped[str] = mapped_column(String(96), ForeignKey("report_runs.id"), index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(String(96))
    data_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_report_events_run_sequence", "report_run_id", "sequence", unique=True),
    )
