from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.db.base import Base
from app.reporting.domain import (
    Report,
    ReportFact,
    ReportFigure,
    ReportTemplateDefinition,
    SourceRef,
    TemplateSection,
)


def test_stage7_domain_tables_are_registered() -> None:
    expected = {
        "report_types",
        "report_templates",
        "report_template_versions",
        "report_template_assets",
        "reports",
        "report_versions",
        "report_runs",
        "report_sections",
        "report_section_runs",
        "report_facts",
        "report_claims",
        "report_citations",
        "report_figures",
        "report_tables",
        "report_artifacts",
        "report_events",
    }
    # Importing db.models is the Alembic metadata registration contract.
    import app.db.models  # noqa: F401

    assert expected.issubset(set(Base.metadata.tables))


def test_report_requires_current_project_and_template_binding() -> None:
    report = Report(
        project_id="project_001",
        report_type="slope_stability",
        template_id="template_slope",
        template_version=2,
        title="边坡稳定性分析报告",
    )
    assert report.status == "draft"
    assert report.current_version == 1


def test_numeric_fact_requires_a_source_ref() -> None:
    with pytest.raises(ValidationError):
        ReportFact(
            report_version_id="report_version_1",
            fact_key="fault_count",
            value=15,
            value_type="integer",
            source_type="data_query",
        )

    fact = ReportFact(
        report_version_id="report_version_1",
        fact_key="fault_count",
        value=15,
        value_type="integer",
        source_type="data_query",
        source_ref=SourceRef(source_type="data_query", source_id="query_1"),
    )
    assert fact.source_ref.source_id == "query_1"


def test_template_definition_rejects_duplicate_or_unknown_sections() -> None:
    with pytest.raises(ValidationError):
        ReportTemplateDefinition(
            template_id="template_1",
            version=1,
            report_type="custom",
            section_schema=[
                TemplateSection(section_key="overview", title="项目概况"),
                TemplateSection(section_key="overview", title="重复章节"),
            ],
        )

    with pytest.raises(ValidationError):
        ReportTemplateDefinition(
            template_id="template_1",
            version=1,
            report_type="custom",
            section_schema=[
                TemplateSection(section_key="summary", title="摘要", depends_on=["missing"]),
            ],
        )


def test_workflow_figure_requires_real_artifact_provenance() -> None:
    with pytest.raises(ValidationError):
        ReportFigure(
            report_version_id="version_1",
            figure_key="slope_map",
            source_type="workflow_artifact",
            image_artifact_id="image_1",
            section_key="gis_analysis",
        )

    figure = ReportFigure(
        report_version_id="version_1",
        figure_key="slope_map",
        source_type="workflow_artifact",
        source_artifact_id="artifact_1",
        image_artifact_id="image_1",
        section_key="gis_analysis",
    )
    assert figure.source_artifact_id == "artifact_1"
