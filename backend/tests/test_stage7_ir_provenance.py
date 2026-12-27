from __future__ import annotations

import pytest

from app.reporting.domain import ReportFact, SourceRef
from app.reporting.planner import ReportSectionPlan
from app.reporting.registries import EvidenceRecord, RegisteredArtifact
from app.reporting.section_generator import SectionEvidencePackage, SectionGenerator


def _plan() -> ReportSectionPlan:
    return ReportSectionPlan(
        section_key="overview",
        title="项目概况",
        level=1,
        order_index=1,
        generation_mode="hybrid",
    )


def test_deterministic_section_ir_projects_fact_citation_artifact_and_table_ids() -> None:
    project_ref = SourceRef(source_type="project_metadata", source_id="project-1")
    query_ref = SourceRef(source_type="data_query", source_id="result-1")
    rag_ref = SourceRef(source_type="rag_evidence", source_id="citation-1")
    artifact_ref = SourceRef(source_type="workflow_artifact", source_id="artifact-1")
    table_ref = SourceRef(source_type="data_query", source_id="table-1")
    fact = ReportFact(
        report_version_id="version-1",
        fact_key="monitoring_count",
        value=15,
        unit="个",
        value_type="integer",
        source_type="data_query",
        source_ref=query_ref,
    )
    evidence = EvidenceRecord(
        citation_id="citation-1",
        document_id="doc-1",
        document_title="规范",
        chunk_id="chunk-1",
        page_start=3,
        citation={"citation_id": "citation-1"},
        evidence={"content": "证据"},
        source_ref=rag_ref,
    )
    artifact = RegisteredArtifact(
        artifact_id="artifact-1",
        artifact_type="map",
        format="png",
        storage_uri="artifact://artifact-1",
        source_ref=artifact_ref,
    )
    package = SectionEvidencePackage(
        section_key="overview",
        project_facts=[fact],
        query_results=[{"result_id": "result-1"}],
        query_source_refs=[query_ref],
        rag_evidence=[evidence],
        citations=[evidence],
        figures=[artifact],
        tables=[
            {
                "table_key": "monitoring_summary",
                "title": "监测汇总",
                "source_refs": [table_ref],
            }
        ],
        table_source_refs=[table_ref],
        source_refs=[project_ref, query_ref, rag_ref, artifact_ref, table_ref],
    )

    result = __import__("asyncio").run(SectionGenerator().generate(_plan(), package))

    assert result.status == "generated"
    assert result.content is not None
    assert result.content.fact_ids == [fact.id]
    assert result.content.citation_ids == ["citation-1"]
    assert result.content.artifact_ids == ["artifact-1"]
    assert result.content.table_keys == ["monitoring_summary"]
    table_block = next(item for item in result.content.blocks if item.block_type == "table_ref")
    assert table_block.table_key == "monitoring_summary"
    assert table_block.source_refs == [table_ref]


def test_ir_provenance_fields_reject_extra_unknown_properties() -> None:
    from app.reporting.section_generator import ContentBlock

    with pytest.raises(ValueError):
        ContentBlock(block_type="paragraph", text="正文", unknown_id="x")
