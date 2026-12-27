from __future__ import annotations

from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class ReportingInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")


class ReportTemplateSearchRequest(ReportingInput):
    report_type: str = Field(validation_alias=AliasChoices("reportType", "report_type"))
    project_id: str | None = Field(
        default=None, validation_alias=AliasChoices("projectId", "project_id")
    )
    template_id: str | None = Field(
        default=None, validation_alias=AliasChoices("templateId", "template_id")
    )
    template_version: int | None = Field(
        default=None, validation_alias=AliasChoices("templateVersion", "template_version")
    )


class ReportTemplateCreateRequest(ReportingInput):
    name: str = Field(min_length=1, max_length=255)
    report_type: str = Field(
        min_length=1,
        max_length=64,
        validation_alias=AliasChoices("reportType", "report_type"),
    )
    description: str = ""
    project_id: str | None = Field(
        default=None, validation_alias=AliasChoices("projectId", "project_id")
    )
    organization_id: str | None = Field(
        default=None, validation_alias=AliasChoices("organizationId", "organization_id")
    )
    scope_type: Literal["system", "organization", "project", "personal"] = Field(
        default="project", validation_alias=AliasChoices("scopeType", "scope_type")
    )
    status: Literal["draft", "published"] = "draft"
    definition: dict[str, Any] | None = None
    style_snapshot: dict[str, Any] = Field(
        default_factory=dict, validation_alias=AliasChoices("styleSnapshot", "style_snapshot")
    )


class ReportTemplateUpdateRequest(ReportingInput):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    project_id: str | None = Field(
        default=None, validation_alias=AliasChoices("projectId", "project_id")
    )
    organization_id: str | None = Field(
        default=None, validation_alias=AliasChoices("organizationId", "organization_id")
    )
    scope_type: Literal["system", "organization", "project", "personal"] | None = Field(
        default=None, validation_alias=AliasChoices("scopeType", "scope_type")
    )
    status: Literal["draft", "published", "archived"] | None = None
    definition: dict[str, Any] | None = None
    style_snapshot: dict[str, Any] | None = Field(
        default=None, validation_alias=AliasChoices("styleSnapshot", "style_snapshot")
    )


class ReportPlanRequest(ReportingInput):
    report_type: str = Field(validation_alias=AliasChoices("reportType", "report_type"))
    project_id: str = Field(validation_alias=AliasChoices("projectId", "project_id"))
    user_request: str = Field(
        min_length=1, validation_alias=AliasChoices("userRequest", "user_request")
    )
    template_id: str | None = Field(
        default=None, validation_alias=AliasChoices("templateId", "template_id")
    )
    template_version: int | None = Field(
        default=None, validation_alias=AliasChoices("templateVersion", "template_version")
    )
    available_sources: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("availableSources", "available_sources"),
    )
    available_artifacts: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("availableArtifacts", "available_artifacts"),
    )
    available_tables: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("availableTables", "available_tables"),
    )


class ReportGenerateRequest(ReportingInput):
    plan_id: str = Field(validation_alias=AliasChoices("planId", "plan_id"))
    project_id: str = Field(validation_alias=AliasChoices("projectId", "project_id"))
    report_id: str | None = Field(
        default=None, validation_alias=AliasChoices("reportId", "report_id")
    )
    packages: dict[str, dict[str, Any]] = Field(default_factory=dict)


class ReportExportRequest(ReportingInput):
    format: str = Field(pattern="^(docx|pdf)$")


class ReportSectionOverrideRequest(ReportingInput):
    content: str = Field(min_length=1)
