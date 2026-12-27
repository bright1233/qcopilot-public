from __future__ import annotations

from app.reporting.domain import ReportTemplateDefinition, ReportTypeDefinition, TemplateSection
from app.reporting.registry import (
    build_default_report_type_registry,
    build_default_template_definition_registry,
)
from app.reporting.template_mapping import TemplateSemanticMapper


def test_hidden_hazard_numeric_headings_map_to_report_semantics() -> None:
    templates = build_default_template_definition_registry()
    report_type = build_default_report_type_registry().get("hidden_hazard_survey")

    result = TemplateSemanticMapper().map(
        templates.get("system_hidden_hazard_survey"), report_type
    )

    assert result.status == "resolved"
    assert result.missing_required_sections == []
    assert result.semantic_key_for("1") == "overview"
    assert result.semantic_key_for("2") == "survey"
    assert result.semantic_key_for("3") == "hazards"
    assert result.source_key_for("conclusion") == "5"


def test_project_summary_numeric_headings_map_to_project_summary_semantics() -> None:
    templates = build_default_template_definition_registry()
    report_type = build_default_report_type_registry().get("project_summary")

    result = TemplateSemanticMapper().map(
        templates.get("system_project_summary"), report_type
    )

    assert result.status == "resolved"
    assert result.semantic_key_for("2") == "data_summary"
    assert result.semantic_key_for("3") == "analysis"


def test_existing_semantic_template_keys_are_preserved() -> None:
    templates = build_default_template_definition_registry()
    report_type = build_default_report_type_registry().get("slope_stability")

    result = TemplateSemanticMapper().map(
        templates.get("system_slope_stability"), report_type
    )

    assert result.status == "resolved"
    assert result.semantic_key_for("overview") == "overview"
    assert result.source_key_for("gis_analysis") == "gis_analysis"


def test_missing_required_section_fails_closed_for_user_review() -> None:
    template = ReportTemplateDefinition(
        template_id="incomplete",
        version=1,
        report_type="custom",
        section_schema=[TemplateSection(section_key="1", title="1 项目概况")],
    )
    report_type = ReportTypeDefinition(
        type_id="custom",
        name="自定义报告",
        required_sections=["overview", "conclusion"],
    )

    result = TemplateSemanticMapper().map(template, report_type)

    assert result.status == "waiting_user"
    assert result.missing_required_sections == ["conclusion"]


def test_duplicate_or_unknown_template_sections_never_map_silently() -> None:
    template = ReportTemplateDefinition(
        template_id="ambiguous",
        version=1,
        report_type="custom",
        section_schema=[
            TemplateSection(section_key="1", title="1 风险分析"),
            TemplateSection(section_key="2", title="2 风险分析"),
            TemplateSection(section_key="3", title="3 未知章节"),
        ],
    )
    report_type = ReportTypeDefinition(
        type_id="custom",
        name="自定义报告",
        required_sections=["assessment"],
    )

    result = TemplateSemanticMapper().map(template, report_type)

    assert result.status == "waiting_user"
    assert set(result.ambiguous_template_sections) == {"1", "2"}
    assert result.unmapped_template_sections == ["3"]
    assert result.semantic_key_for("1") is None
    assert result.source_key_for("assessment") is None
