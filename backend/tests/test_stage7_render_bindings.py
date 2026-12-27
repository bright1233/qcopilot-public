from __future__ import annotations

from app.reporting.domain import SourceRef, TemplatePlaceholder
from app.reporting.registries import EvidenceRecord, RegisteredArtifact
from app.reporting.render_bindings import RenderBindingResolver
from app.reporting.resolvers import ProjectContext
from app.reporting.section_generator import SectionEvidencePackage


def _project() -> ProjectContext:
    source = SourceRef(source_type="project_metadata", source_id="project-1")
    return ProjectContext(
        project_id="project-1",
        name="脱敏项目 A",
        description="边坡稳定性示范项目",
        metadata={"location": "北区", "area": "12.5 km²"},
        source_refs=[source],
    )


def test_project_and_report_bindings_use_real_context_source() -> None:
    placeholders = [
        TemplatePlaceholder(key="project.name", placeholder_type="project_field"),
        TemplatePlaceholder(key="project.location", placeholder_type="project_field"),
        TemplatePlaceholder(key="report.date", placeholder_type="date"),
    ]

    result = RenderBindingResolver().resolve(
        placeholders,
        project_context=_project(),
        packages={},
        template_section_keys=set(),
        report_date="2026-08-17",
    )

    assert result.status == "resolved"
    assert result.bindings == {
        "project.name": "脱敏项目 A",
        "project.location": "北区",
        "report.date": "2026-08-17",
    }
    assert [item.source_id for item in result.source_refs] == ["project-1"]


def test_missing_project_field_is_waiting_user() -> None:
    placeholder = TemplatePlaceholder(key="project.owner", placeholder_type="project_field")

    result = RenderBindingResolver().resolve(
        [placeholder],
        project_context=_project(),
        packages={},
        template_section_keys=set(),
    )

    assert result.status == "waiting_user"
    assert result.records[0].status == "waiting_user"
    assert result.records[0].key == "project.owner"


def test_data_query_binding_requires_a_unique_real_result_value() -> None:
    source = SourceRef(source_type="data_query", source_id="result-1")
    package = SectionEvidencePackage(
        section_key="overview",
        query_results=[{"result_id": "result-1", "monitoring_count": 15}],
        query_source_refs=[source],
    )
    placeholder = TemplatePlaceholder(
        key="data.query.monitoring_count", placeholder_type="data_query"
    )

    result = RenderBindingResolver().resolve(
        [placeholder],
        project_context=_project(),
        packages={"overview": package},
        template_section_keys={"overview"},
    )

    assert result.status == "resolved"
    assert result.bindings["data.query.monitoring_count"] == "15"
    assert result.records[0].source_refs == [source]


def test_conflicting_data_query_values_fail_closed() -> None:
    package = SectionEvidencePackage(
        section_key="overview",
        query_results=[
            {"result_id": "result-1", "monitoring_count": 15},
            {"result_id": "result-2", "monitoring_count": 14},
        ],
        query_source_refs=[
            SourceRef(source_type="data_query", source_id="result-1"),
            SourceRef(source_type="data_query", source_id="result-2"),
        ],
    )

    result = RenderBindingResolver().resolve(
        [
            TemplatePlaceholder(
                key="data.query.monitoring_count", placeholder_type="data_query"
            )
        ],
        project_context=_project(),
        packages={"overview": package},
        template_section_keys={"overview"},
    )

    assert result.status == "waiting_source"
    assert result.records[0].status == "waiting_source"
    assert "conflict" in result.records[0].reason


def test_citation_and_consumed_sections_require_real_outputs() -> None:
    rag_source = SourceRef(source_type="rag_evidence", source_id="citation-1")
    evidence = EvidenceRecord(
        citation_id="citation-1",
        document_id="doc-1",
        document_title="地质规范",
        chunk_id="chunk-1",
        page_start=8,
        citation={"citation_id": "citation-1"},
        evidence={"content": "规范内容"},
        source_ref=rag_source,
    )
    figure_source = SourceRef(source_type="workflow_artifact", source_id="figure-1")
    figure_path = RegisteredArtifact(
        artifact_id="figure-1",
        artifact_type="map",
        format="png",
        storage_uri="artifact://figure-1",
        source_ref=figure_source,
    )
    table_source = SourceRef(source_type="data_query", source_id="table-1")
    package = SectionEvidencePackage(
        section_key="overview",
        rag_evidence=[evidence],
        citations=[evidence],
        figures=[figure_path],
        tables=[{"table_key": "hazard_inventory"}],
        table_source_refs=[table_source],
    )
    placeholders = [
        TemplatePlaceholder(key="rag.citation.citation-1", placeholder_type="rag_evidence"),
        TemplatePlaceholder(key="section.overview.content", placeholder_type="section_content"),
        TemplatePlaceholder(key="figure.figure-1", placeholder_type="figure"),
        TemplatePlaceholder(key="table.hazard_inventory", placeholder_type="table"),
        TemplatePlaceholder(key="rag.citation.missing", placeholder_type="rag_evidence"),
    ]

    result = RenderBindingResolver().resolve(
        placeholders,
        project_context=_project(),
        packages={"overview": package},
        template_section_keys={"overview"},
    )

    assert result.status == "waiting_source"
    assert "[citation-1] 地质规范 p.8" == result.bindings["rag.citation.citation-1"]
    assert set(result.consumed_keys) == {
        "section.overview.content",
        "figure.figure-1",
        "table.hazard_inventory",
    }
    assert result.records[-1].key == "rag.citation.missing"
