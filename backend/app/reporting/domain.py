"""Pydantic contracts for the controlled Stage 7 report production engine.

These models describe persisted report state and provenance.  They deliberately
do not contain rendering or LLM behavior; those concerns consume these
contracts in later Stage 7 steps.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

ReportStatus = Literal[
    "draft",
    "planning",
    "generating",
    "reviewing",
    "ready",
    "failed",
    "archived",
    "docx_ready_pdf_failed",
]
ReportRunStatus = Literal[
    "pending",
    "planning",
    "resolving_sources",
    "waiting_dependency",
    "waiting_user",
    "paused",
    "generating",
    "validating",
    "rendering_docx",
    "rendering_pdf",
    "reviewing",
    "completed",
    "failed",
    "cancelled",
    "docx_ready_pdf_failed",
]
SectionRunStatus = Literal[
    "pending",
    "ready",
    "resolving_source",
    "generating",
    "validating",
    "repairing",
    "completed",
    "failed",
    "skipped",
    "waiting_source",
    "waiting_user",
]
SectionGenerationMode = Literal[
    "fixed",
    "generated",
    "hybrid",
    "data_only",
    "figure_only",
    "table_only",
    "manual",
]
FactSourceType = Literal[
    "project_metadata",
    "data_query",
    "rag_evidence",
    "workflow_artifact",
    "manual_user_input",
]
ArtifactSourceType = Literal[
    "workflow_artifact",
    "project_file",
    "generated_chart",
    "map_export",
    "uploaded_image",
]


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:16]}"


class DomainModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class SourceRef(DomainModel):
    """Stable reference to a source controlled by an existing subsystem."""

    source_type: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    locator: str | None = None
    source_version: str | None = None
    permission_context: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ReportTypeDefinition(DomainModel):
    type_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    required_sections: list[str] = Field(default_factory=list)
    optional_sections: list[str] = Field(default_factory=list)
    required_source_categories: list[str] = Field(default_factory=list)
    required_validators: list[str] = Field(default_factory=list)
    default_template_id: str | None = None
    source_priority: list[str] = Field(default_factory=list)


class TemplatePlaceholder(DomainModel):
    key: str = Field(min_length=1)
    placeholder_type: Literal[
        "text",
        "number",
        "date",
        "project_field",
        "section_content",
        "data_query",
        "rag_evidence",
        "workflow_artifact",
        "figure",
        "table",
        "manual",
    ]
    required: bool = True
    section_key: str | None = None
    instruction: str = ""


class FigureSlot(DomainModel):
    figure_key: str = Field(min_length=1)
    section_key: str
    required: bool = False
    source_type: ArtifactSourceType | None = None
    caption_template: str = ""


class TableSlot(DomainModel):
    table_key: str = Field(min_length=1)
    section_key: str
    required: bool = False
    columns: list[str] = Field(default_factory=list)
    caption_template: str = ""


class TemplateSection(DomainModel):
    section_key: str = Field(min_length=1)
    title: str = Field(min_length=1)
    level: int = Field(default=1, ge=1, le=9)
    parent_section_key: str | None = None
    order_index: int = Field(default=0, ge=0)
    generation_mode: SectionGenerationMode = "generated"
    depends_on: list[str] = Field(default_factory=list)
    instruction: str = ""
    required_sources: list[str] = Field(default_factory=list)
    required_artifacts: list[str] = Field(default_factory=list)
    required_tables: list[str] = Field(default_factory=list)


class ReportTemplateDefinition(DomainModel):
    template_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    report_type: str = Field(min_length=1)
    title_schema: dict[str, Any] = Field(default_factory=dict)
    section_schema: list[TemplateSection] = Field(default_factory=list)
    fixed_paragraphs: list[dict[str, Any]] = Field(default_factory=list)
    style_schema: dict[str, Any] = Field(default_factory=dict)
    numbering_schema: dict[str, Any] = Field(default_factory=dict)
    header_footer_schema: dict[str, Any] = Field(default_factory=dict)
    placeholders: list[TemplatePlaceholder] = Field(default_factory=list)
    figure_slots: list[FigureSlot] = Field(default_factory=list)
    table_slots: list[TableSlot] = Field(default_factory=list)
    appendix_schema: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_section_keys(self) -> ReportTemplateDefinition:
        keys = [section.section_key for section in self.section_schema]
        if len(keys) != len(set(keys)):
            raise ValueError("template section_key values must be unique")
        unknown_dependencies = {
            dependency
            for section in self.section_schema
            for dependency in section.depends_on
            if dependency not in set(keys)
        }
        if unknown_dependencies:
            raise ValueError(
                f"template dependencies reference unknown sections: {sorted(unknown_dependencies)}"
            )
        if self.template_id and any(
            slot.section_key not in set(keys) and slot.section_key != "unbound"
            for slot in [*self.figure_slots, *self.table_slots]
        ):
            raise ValueError("template figure/table slot references an unknown section")
        return self


class ReportTemplate(DomainModel):
    id: str = Field(default_factory=lambda: _id("template"))
    project_id: str | None = None
    organization_id: str | None = None
    name: str = Field(min_length=1)
    report_type: str = Field(min_length=1)
    description: str = ""
    scope_type: Literal["system", "organization", "project", "personal"] = "system"
    current_version: int = Field(default=1, ge=1)
    status: Literal["draft", "published", "archived"] = "draft"
    created_by: str = "system"
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ReportTemplateVersion(DomainModel):
    id: str = Field(default_factory=lambda: _id("template_version"))
    template_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    source_file_id: str | None = None
    definition: ReportTemplateDefinition
    style_snapshot: dict[str, Any] = Field(default_factory=dict)
    created_by: str = "system"
    created_at: datetime | None = None
    published: bool = False


class Report(DomainModel):
    id: str = Field(default_factory=lambda: _id("report"))
    project_id: str = Field(min_length=1)
    report_type: str = Field(min_length=1)
    template_id: str = Field(min_length=1)
    template_version: int = Field(ge=1)
    title: str = Field(min_length=1)
    status: ReportStatus = "draft"
    current_version: int = Field(default=1, ge=1)
    created_by: str = "system"
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ReportVersion(DomainModel):
    id: str = Field(default_factory=lambda: _id("report_version"))
    report_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    template_version: int = Field(ge=1)
    plan: dict[str, Any] = Field(default_factory=dict)
    content_snapshot: dict[str, Any] = Field(default_factory=dict)
    source_snapshot: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None
    created_by: str = "system"
    status: Literal["draft", "reviewing", "ready", "failed", "archived"] = "draft"


class ReportSection(DomainModel):
    id: str = Field(default_factory=lambda: _id("report_section"))
    report_version_id: str = Field(min_length=1)
    section_key: str = Field(min_length=1)
    parent_section_key: str | None = None
    title: str = Field(min_length=1)
    level: int = Field(default=1, ge=1, le=9)
    order_index: int = Field(default=0, ge=0)
    generation_mode: SectionGenerationMode = "generated"
    required_sources: list[str] = Field(default_factory=list)
    required_artifacts: list[str] = Field(default_factory=list)
    required_tables: list[str] = Field(default_factory=list)
    status: SectionRunStatus = "pending"
    content: dict[str, Any] = Field(default_factory=dict)
    content_text: str = ""
    manual_override: bool = False
    validation: dict[str, Any] = Field(default_factory=dict)


class ReportRun(DomainModel):
    id: str = Field(default_factory=lambda: _id("report_run"))
    report_id: str = Field(min_length=1)
    report_version: int = Field(ge=1)
    project_id: str = Field(min_length=1)
    task_id: str | None = None
    status: ReportRunStatus = "pending"
    progress: float = Field(default=0, ge=0, le=100)
    current_stage: str = "pending"
    created_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    input_snapshot: dict[str, Any] = Field(default_factory=dict)
    output_artifacts: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
    created_by: str = "system"


class ReportSectionRun(DomainModel):
    id: str = Field(default_factory=lambda: _id("section_run"))
    report_run_id: str = Field(min_length=1)
    report_section_id: str = Field(min_length=1)
    section_key: str = Field(min_length=1)
    status: SectionRunStatus = "pending"
    progress: float = Field(default=0, ge=0, le=100)
    attempt: int = Field(default=1, ge=1)
    input_snapshot: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    worker_task_id: str | None = None


class ReportFact(DomainModel):
    id: str = Field(default_factory=lambda: _id("fact"))
    report_version_id: str = Field(min_length=1)
    section_id: str | None = None
    fact_key: str = Field(min_length=1)
    value: Any
    unit: str | None = None
    value_type: str = Field(min_length=1)
    source_type: FactSourceType
    source_ref: SourceRef
    confidence_class: str = "verified"
    validated: bool = False
    validation: dict[str, Any] = Field(default_factory=dict)


class ReportClaim(DomainModel):
    id: str = Field(default_factory=lambda: _id("claim"))
    report_version_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    claim_type: Literal[
        "numeric",
        "categorical",
        "spatial",
        "document_fact",
        "derived",
        "interpretation",
        "recommendation",
    ]
    text: str = Field(min_length=1)
    source_refs: list[SourceRef] = Field(default_factory=list)
    validation_status: Literal["pending", "valid", "invalid", "conflict"] = "pending"
    validation: dict[str, Any] = Field(default_factory=dict)


class ReportCitation(DomainModel):
    id: str = Field(default_factory=lambda: _id("report_citation"))
    report_version_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    citation_id: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    document_title: str = Field(min_length=1)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    chunk_id: str | None = None
    evidence_id: str | None = None
    source_version: str | None = None


class ReportFigure(DomainModel):
    id: str = Field(default_factory=lambda: _id("figure"))
    report_version_id: str = Field(min_length=1)
    figure_key: str = Field(min_length=1)
    title: str = ""
    caption: str = ""
    source_type: ArtifactSourceType
    source_artifact_id: str | None = None
    source_file_id: str | None = None
    image_artifact_id: str = Field(min_length=1)
    section_key: str = Field(min_length=1)
    order_index: int = Field(default=0, ge=0)
    width: float | None = Field(default=None, gt=0)
    height: float | None = Field(default=None, gt=0)
    provenance: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_source(self) -> ReportFigure:
        if self.source_type == "workflow_artifact" and not self.source_artifact_id:
            raise ValueError("workflow_artifact figures require source_artifact_id")
        if self.source_type == "project_file" and not self.source_file_id:
            raise ValueError("project_file figures require source_file_id")
        return self


class ReportTable(DomainModel):
    id: str = Field(default_factory=lambda: _id("table"))
    report_version_id: str = Field(min_length=1)
    table_key: str = Field(min_length=1)
    title: str = ""
    caption: str = ""
    columns: list[dict[str, Any]] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    source_refs: list[SourceRef] = Field(default_factory=list)
    section_key: str = Field(min_length=1)
    order_index: int = Field(default=0, ge=0)
    validation: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_sources(self) -> ReportTable:
        if not self.source_refs:
            raise ValueError("report tables require at least one SourceRef")
        return self


class ReportArtifact(DomainModel):
    id: str = Field(default_factory=lambda: _id("report_artifact"))
    report_run_id: str = Field(min_length=1)
    report_version_id: str = Field(min_length=1)
    artifact_id: str = Field(min_length=1)
    artifact_type: str = Field(min_length=1)
    format: str = Field(min_length=1)
    storage_uri: str = Field(min_length=1)
    status: Literal["temporary", "healthy", "failed", "missing"] = "healthy"
    temporary: bool = False
    provenance: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class ReportEvent(DomainModel):
    id: str = Field(default_factory=lambda: _id("report_event"))
    report_run_id: str = Field(min_length=1)
    task_id: str | None = None
    sequence: int = Field(ge=1)
    event_type: str = Field(min_length=1)
    data: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None
