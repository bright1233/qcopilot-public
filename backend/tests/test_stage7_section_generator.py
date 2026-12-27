from __future__ import annotations

import asyncio

from app.reporting.domain import ReportFact, SourceRef
from app.reporting.planner import ReportSectionPlan
from app.reporting.registries import EvidenceRecord, RegisteredArtifact
from app.reporting.section_generator import (
    ContentBlock,
    ReportContentIR,
    SectionEvidencePackage,
    SectionGenerator,
)


def _plan() -> ReportSectionPlan:
    return ReportSectionPlan(
        section_key="overview",
        title="项目概况",
        level=1,
        order_index=0,
        generation_mode="generated",
    )


def _package() -> SectionEvidencePackage:
    fact_ref = SourceRef(source_type="project_metadata", source_id="project-1")
    query_ref = SourceRef(source_type="data_query", source_id="result-1")
    citation_ref = SourceRef(source_type="rag_evidence", source_id="C-1")
    artifact_ref = SourceRef(source_type="workflow_artifact", source_id="artifact-1")
    fact = ReportFact(
        report_version_id="version-1",
        section_id="section-1",
        fact_key="project_area",
        value=2.35,
        unit="km²",
        value_type="number",
        source_type="project_metadata",
        source_ref=fact_ref,
    )
    evidence = EvidenceRecord(
        citation_id="C-1",
        evidence_id="E-1",
        document_id="doc-1",
        document_title="项目资料",
        chunk_id="chunk-1",
        page_start=3,
        citation={
            "citation_id": "C-1",
            "document_id": "doc-1",
            "document_title": "项目资料",
            "chunk_id": "chunk-1",
            "page_start": 3,
        },
        evidence={
            "evidence_id": "E-1",
            "document_id": "doc-1",
            "chunk_id": "chunk-1",
            "content": "项目资料",
        },
        source_ref=citation_ref,
    )
    artifact = RegisteredArtifact(
        artifact_id="artifact-1",
        artifact_type="map",
        format="png",
        storage_uri="artifact://artifact-1",
        workflow_run_id="run-1",
        node_run_id="node-1",
        source_ref=artifact_ref,
    )
    return SectionEvidencePackage(
        section_key="overview",
        template_instruction="只写项目事实",
        project_facts=[fact],
        query_results=[{"result_id": "result-1", "query_type": "aggregate"}],
        query_source_refs=[query_ref],
        rag_evidence=[evidence],
        citations=[evidence],
        workflow_artifacts=[artifact],
        figures=[artifact],
    )


def test_section_evidence_package_is_section_scoped_and_source_backed() -> None:
    package = _package()

    assert package.section_key == "overview"
    assert {item.source_id for item in package.source_refs} == {
        "project-1",
        "result-1",
        "C-1",
        "artifact-1",
    }
    assert package.previous_section_summary == ""


def test_section_generator_creates_controlled_ir_from_package() -> None:
    result = asyncio.run(SectionGenerator().generate(_plan(), _package()))

    assert result.status == "generated"
    assert result.content is not None
    assert all(
        block.source_refs
        for block in result.content.blocks
        if block.block_type in {"paragraph", "quote"}
    )
    assert {item.source_id for item in result.source_refs} == {
        "project-1",
        "result-1",
        "C-1",
        "artifact-1",
    }


def test_section_generator_returns_explicit_placeholder_for_missing_source() -> None:
    package = SectionEvidencePackage(
        section_key="overview",
        missing_requirements=[
            {
                "requirement_type": "missing_project_field",
                "requirement_id": "overview:location",
                "section_key": "overview",
                "message": "缺少项目位置",
                "resolution": "waiting_user",
            }
        ],
    )

    result = asyncio.run(SectionGenerator().generate(_plan(), package))

    assert result.status == "waiting_user"
    assert result.content is not None
    assert result.content.missing_requirements == ["overview:location"]
    assert result.content.blocks[-1].metadata["placeholder"] is True


def test_section_generator_rejects_writer_source_outside_package() -> None:
    async def writer(_plan, _package):
        return ReportContentIR(
            section_key="overview",
            title="项目概况",
            blocks=[
                ContentBlock(
                    block_type="paragraph",
                    text="未经登记的事实",
                    source_refs=[SourceRef(source_type="data_query", source_id="not-registered")],
                )
            ],
        )

    result = asyncio.run(SectionGenerator(writer=writer).generate(_plan(), _package()))

    assert result.status == "failed"
    assert "outside" in result.message


def test_section_generator_preserves_manual_override() -> None:
    existing = ReportContentIR(
        section_key="overview",
        title="人工审阅后的项目概况",
        blocks=[ContentBlock(block_type="paragraph", text="人工内容")],
    )

    result = asyncio.run(
        SectionGenerator().generate(
            _plan(),
            _package(),
            existing_content=existing,
            manual_override=True,
        )
    )

    assert result.status == "manual_override"
    assert result.content is existing
