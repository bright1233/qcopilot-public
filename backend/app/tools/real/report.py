"""Real Stage 7 Report Agent tool handlers.

These handlers deliberately call the persisted Report Agent service.  They do
not synthesize a report payload and they do not provide a mock fallback.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.reporting import (
    ReportGenerateRequest,
    ReportPlanRequest,
    ReportTemplateSearchRequest,
)
from app.tools.schemas import ToolContext

if TYPE_CHECKING:
    from app.reporting.api_service import ReportAgentService


class ReportSearchTemplateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_type: str = Field(min_length=1)
    project_id: str | None = None
    template_id: str | None = None
    template_version: int | None = None


class ReportPlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_type: str = Field(default="project_summary", min_length=1)
    project_id: str | None = None
    user_request: str = Field(min_length=1)
    template_id: str | None = None
    template_version: int | None = None
    available_sources: list[str] = Field(default_factory=list)
    available_artifacts: list[str] = Field(default_factory=list)
    available_tables: list[str] = Field(default_factory=list)


class ReportGenerateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    report_id: str | None = None
    packages: dict[str, dict[str, Any]] = Field(default_factory=dict)


class ReportResumeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1)


class ReportExportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1)
    format: Literal["docx", "pdf"]


def _service(context: ToolContext) -> ReportAgentService:
    from app.reporting.api_service import ReportAgentService

    database_url = context.metadata.get("report_database_url")
    return ReportAgentService(database_url if isinstance(database_url, str) else None)


async def report_search_template_handler(
    params: dict[str, Any], context: ToolContext
) -> dict[str, Any]:
    parsed = ReportSearchTemplateInput.model_validate(params)
    return _service(context).search_templates(
        ReportTemplateSearchRequest(
            reportType=parsed.report_type,
            projectId=parsed.project_id or context.project_id,
            templateId=parsed.template_id,
            templateVersion=parsed.template_version,
        )
    )


async def report_plan_handler(params: dict[str, Any], context: ToolContext) -> dict[str, Any]:
    parsed = ReportPlanInput.model_validate(params)
    project_id = parsed.project_id or context.project_id
    if not project_id:
        from app.reporting.api_service import ReportAgentError

        raise ReportAgentError(
            "report.plan requires a project_id",
            status="waiting_user",
            code="missing_project_id",
        )
    result = _service(context).plan(
        ReportPlanRequest(
            reportType=parsed.report_type,
            projectId=project_id,
            userRequest=parsed.user_request,
            templateId=parsed.template_id,
            templateVersion=parsed.template_version,
            availableSources=parsed.available_sources,
            availableArtifacts=parsed.available_artifacts,
            availableTables=parsed.available_tables,
        )
    )
    # The follow-up report.generate call must use the authenticated project
    # scope, not infer one from model output or the visible report title.
    return {**result, "projectId": project_id}


async def report_generate_handler(
    params: dict[str, Any], context: ToolContext
) -> dict[str, Any]:
    parsed = ReportGenerateInput.model_validate(params)
    return _service(context).generate(
        ReportGenerateRequest(
            planId=parsed.plan_id,
            projectId=parsed.project_id,
            reportId=parsed.report_id,
            packages=parsed.packages,
        )
    )


async def report_resume_handler(
    params: dict[str, Any], context: ToolContext
) -> dict[str, Any]:
    parsed = ReportResumeInput.model_validate(params)
    return _service(context).resume(parsed.run_id)


async def report_export_handler(
    params: dict[str, Any], context: ToolContext
) -> dict[str, Any]:
    parsed = ReportExportInput.model_validate(params)
    return _service(context).export(parsed.run_id, parsed.format)
