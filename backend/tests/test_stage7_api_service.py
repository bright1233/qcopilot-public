from __future__ import annotations

from app.core.config import settings
from app.reporting.api_service import ReportAgentError, ReportAgentService
from app.schemas.reporting import ReportPlanRequest, ReportTemplateSearchRequest


def test_report_agent_search_template_uses_published_registry() -> None:
    service = ReportAgentService(settings.stage4_database_url)

    result = service.search_templates(
        ReportTemplateSearchRequest(reportType="project_summary")
    )

    assert result["status"] == "resolved"
    assert result["selected"]["templateId"] == "system_project_summary"
    assert result["selected"]["sections"] == 4


def test_report_agent_search_template_reports_missing_published_template() -> None:
    service = ReportAgentService(settings.stage4_database_url)

    result = service.search_templates(ReportTemplateSearchRequest(reportType="mine_geology"))

    assert result["status"] == "missing"
    assert result["selected"] is None


def test_report_plan_request_accepts_frontend_camel_case() -> None:
    request = ReportPlanRequest(
        reportType="project_summary",
        projectId="project-1",
        userRequest="生成项目报告",
        availableSources=["project_metadata"],
    )

    assert request.report_type == "project_summary"
    assert request.project_id == "project-1"
    assert request.available_sources == ["project_metadata"]


def test_report_agent_error_is_explicit_for_unknown_report_type() -> None:
    service = ReportAgentService(settings.stage4_database_url)

    try:
        service.search_templates(ReportTemplateSearchRequest(reportType="not-a-report"))
    except ReportAgentError as error:
        assert error.code == "unknown_report_type"
    else:
        raise AssertionError("unknown report type must not be silently accepted")
