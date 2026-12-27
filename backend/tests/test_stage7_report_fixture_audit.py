from __future__ import annotations

import asyncio
import json
from pathlib import Path

from app.reporting.domain import ReportFact, SourceRef
from app.reporting.planner import MissingRequirement, ReportSectionPlan
from app.reporting.registries import EvidenceRecord, RegisteredArtifact
from app.reporting.section_generator import SectionEvidencePackage, SectionGenerator
from scripts.stage7_report_fixture_audit import audit_docx

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "runtime"
    / "stage75"
    / "artifacts"
    / "reports"
    / "report_run_29c12bf9ad4c4e00.docx"
)
EVIDENCE = (
    Path(__file__).resolve().parents[2]
    / "runtime"
    / "stage7"
    / "baseline"
    / "stage0-docx-audit.json"
)


def test_stage75_fixture_is_registered_with_known_defects() -> None:
    result = audit_docx(FIXTURE)

    assert result["zip_ok"] is True
    assert result["unresolved_placeholder_count"] == 13
    assert result["unresolved_placeholder_unique_count"] == 10
    assert result["duplicate_heading_labels"]
    assert result["table_count"] == 2
    assert result["inline_shape_count"] == 1
    assert result["missing_image_alt_count"] == 1
    assert result["table_header_count"] == 0
    assert result["render_runtime"]["status"] == "blocked_runtime"


def test_stage75_bad_fixture_audit_is_frozen() -> None:
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))

    assert evidence["zip_ok"] is True
    assert evidence["unresolved_placeholder_count"] == 13
    assert "project.name" in evidence["legacy_placeholders"]
    assert "1 1 项目概况" in evidence["headings"]
    assert evidence["missing_image_alt_count"] == 1


def _complete_source_sample() -> SectionEvidencePackage:
    project_ref = SourceRef(source_type="project_metadata", source_id="project-001")
    query_ref = SourceRef(source_type="data_query", source_id="result-hazard-1")
    citation_ref = SourceRef(source_type="rag_evidence", source_id="C-hazard-1")
    artifact_ref = SourceRef(
        source_type="workflow_artifact",
        source_id="artifact-hazard-map-1",
        permission_context="project:project-001",
    )
    fact = ReportFact(
        report_version_id="version-1",
        section_id="overview",
        fact_key="project_name",
        value="脱敏边坡稳定性示范项目 A",
        value_type="string",
        source_type="project_metadata",
        source_ref=project_ref,
    )
    evidence = EvidenceRecord(
        citation_id="C-hazard-1",
        evidence_id="E-hazard-1",
        document_id="doc-hazard-1",
        document_title="脱敏地质资料",
        chunk_id="chunk-hazard-1",
        page_start=12,
        citation={
            "citation_id": "C-hazard-1",
            "document_id": "doc-hazard-1",
            "document_title": "脱敏地质资料",
            "chunk_id": "chunk-hazard-1",
            "page_start": 12,
        },
        evidence={
            "evidence_id": "E-hazard-1",
            "document_id": "doc-hazard-1",
            "chunk_id": "chunk-hazard-1",
            "content": "脱敏致灾因素证据",
        },
        source_ref=citation_ref,
    )
    artifact = RegisteredArtifact(
        artifact_id="artifact-hazard-map-1",
        artifact_type="map_export",
        format="png",
        storage_uri="artifact://artifact-hazard-map-1",
        workflow_run_id="workflow-run-hazard-1",
        node_run_id="workflow-node-hazard-1",
        source_ref=artifact_ref,
    )
    return SectionEvidencePackage(
        section_key="overview",
        project_facts=[fact],
        query_results=[{"result_id": "result-hazard-1", "query_type": "attribute"}],
        query_source_refs=[query_ref],
        rag_evidence=[evidence],
        citations=[evidence],
        workflow_artifacts=[artifact],
        figures=[artifact],
        tables=[
            {
                "table_key": "hazard_inventory",
                "source_refs": [query_ref],
            }
        ],
        table_source_refs=[query_ref],
    )


def test_complete_source_sample_contains_project_and_query_sources() -> None:
    package = _complete_source_sample()

    assert {item.source_type for item in package.source_refs} == {
        "project_metadata",
        "data_query",
        "rag_evidence",
        "workflow_artifact",
    }
    assert package.project_facts[0].source_ref.source_id == "project-001"
    assert package.query_source_refs[0].source_id == "result-hazard-1"
    assert package.citations[0].citation_id == "C-hazard-1"
    assert package.figures[0].artifact_id == "artifact-hazard-map-1"
    assert package.tables[0]["table_key"] == "hazard_inventory"


def test_missing_project_field_is_waiting_user() -> None:
    package = SectionEvidencePackage(
        section_key="overview",
        missing_requirements=[
            MissingRequirement(
                requirement_type="missing_project_field",
                requirement_id="overview:location",
                section_key="overview",
                message="缺少项目位置",
                resolution="waiting_user",
            )
        ],
    )
    plan = ReportSectionPlan(
        section_key="overview",
        title="项目概况",
        level=1,
        order_index=0,
        generation_mode="generated",
    )

    result = asyncio.run(SectionGenerator().generate(plan, package))

    assert result.status == "waiting_user"
    assert result.content is not None
    assert result.content.missing_requirements == ["overview:location"]


def test_missing_citation_is_waiting_source() -> None:
    package = SectionEvidencePackage(
        section_key="survey",
        missing_requirements=[
            MissingRequirement(
                requirement_type="missing_document_evidence",
                requirement_id="survey:rag_evidence",
                section_key="survey",
                message="缺少 Stage 5 Citation",
                resolution="run_rag_search",
            )
        ],
    )
    plan = ReportSectionPlan(
        section_key="survey",
        title="普查范围与方法",
        level=1,
        order_index=0,
        generation_mode="generated",
    )

    result = asyncio.run(SectionGenerator().generate(plan, package))

    assert result.status == "waiting_source"
    assert result.content is not None
    assert result.content.missing_requirements == ["survey:rag_evidence"]


def test_missing_figure_and_table_are_explicit_dependencies() -> None:
    package = SectionEvidencePackage(
        section_key="assessment",
        missing_requirements=[
            MissingRequirement(
                requirement_type="missing_figure",
                requirement_id="assessment:hazard_map",
                section_key="assessment",
                message="缺少风险地图",
                resolution="run_workflow",
            ),
            MissingRequirement(
                requirement_type="missing_table",
                requirement_id="assessment:hazard_inventory",
                section_key="assessment",
                message="缺少致灾因素清单",
                resolution="run_data_query",
            ),
        ],
    )
    plan = ReportSectionPlan(
        section_key="assessment",
        title="风险分析",
        level=1,
        order_index=0,
        generation_mode="generated",
    )

    result = asyncio.run(SectionGenerator().generate(plan, package))

    assert result.status == "waiting_source"
    assert result.content is not None
    assert result.content.missing_requirements == [
        "assessment:hazard_map",
        "assessment:hazard_inventory",
    ]
