from __future__ import annotations

from app.core.config import settings
from app.reporting.planner import ReportPlanner
from app.reporting.registry import (
    build_default_report_type_registry,
    build_default_template_definition_registry,
)


def test_default_report_plan_delivers_docx_without_pdf() -> None:
    planner = ReportPlanner()
    report_type = build_default_report_type_registry().get("project_summary")
    template = build_default_template_definition_registry().get("system_project_summary", 1)
    plan = planner.plan(
        user_request="生成项目总结报告",
        report_type=report_type,
        template=template,
        project_name="测试项目",
        available_source_categories={"project_metadata"},
        available_artifacts=set(),
        available_tables=set(),
    )

    assert "docx" in plan.estimated_outputs
    assert "pdf" not in plan.estimated_outputs
    assert settings.report_pdf_enabled is False
