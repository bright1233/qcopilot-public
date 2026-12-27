from __future__ import annotations

from app.reporting.claims import NumericValidationResult
from app.reporting.domain import ReportFact, SourceRef
from app.reporting.planner import ReportSectionPlan
from app.reporting.registries import RegisteredArtifact
from app.reporting.section_generator import ContentBlock, ReportContentIR, SectionEvidencePackage
from app.reporting.section_validation import (
    CrossSectionValidator,
    SectionReview,
    SectionValidator,
)
from app.reporting.validators import (
    ArtifactProvenanceValidationResult,
    CitationValidationResult,
)


def _fact(value: int, source_id: str = "result-1") -> ReportFact:
    return ReportFact(
        report_version_id="version-1",
        section_id="section-1",
        fact_key="fault_count",
        value=value,
        unit="条",
        value_type="integer",
        source_type="data_query",
        source_ref=SourceRef(source_type="data_query", source_id=source_id),
    )


def _artifact() -> RegisteredArtifact:
    return RegisteredArtifact(
        artifact_id="artifact-1",
        artifact_type="map",
        format="png",
        storage_uri="artifact://artifact-1",
        source_ref=SourceRef(
            source_type="workflow_artifact",
            source_id="artifact-1",
            permission_context="project:project-1",
        ),
    )


def _valid_section() -> tuple[ReportSectionPlan, SectionEvidencePackage, ReportContentIR]:
    source = SourceRef(source_type="project_metadata", source_id="project-1")
    fact = ReportFact(
        report_version_id="version-1",
        section_id="section-1",
        fact_key="project_name",
        value="北区项目",
        value_type="string",
        source_type="project_metadata",
        source_ref=source,
    )
    plan = ReportSectionPlan(
        section_key="overview",
        title="项目概况",
        level=1,
        order_index=0,
        generation_mode="generated",
        required_sources=["project_metadata"],
        required_artifacts=["artifact-1"],
        required_tables=["table-1"],
    )
    package = SectionEvidencePackage(
        section_key="overview",
        project_facts=[fact],
        figures=[_artifact()],
        tables=[{"table_key": "table-1", "source_refs": [source]}],
        table_source_refs=[source],
    )
    content = ReportContentIR(
        section_key="overview",
        title="项目概况",
        blocks=[
            ContentBlock(block_type="heading", text="项目概况"),
            ContentBlock(block_type="paragraph", text="项目名称：北区项目", source_refs=[source]),
        ],
        source_refs=[source],
    )
    return plan, package, content


def test_section_validator_passes_only_when_required_sources_and_structure_are_present() -> None:
    plan, package, content = _valid_section()
    result = SectionValidator().validate(
        plan,
        package,
        content,
        numeric_validation=NumericValidationResult(
            valid=True,
            numeric_claim_count=0,
            unsupported_numeric_claim_count=0,
            unsupported_numeric_claim_rate=0,
        ),
        citation_validation=CitationValidationResult(
            valid=True,
            invalid_citation_count=0,
            invalid_citation_rate=0,
        ),
        artifact_validation=ArtifactProvenanceValidationResult(
            valid=True,
            valid_artifact_count=1,
            invalid_artifact_count=0,
        ),
    )

    assert result.status == "passed"
    assert result.valid is True


def test_section_validator_waits_for_user_when_placeholder_source_is_missing() -> None:
    plan, _, _ = _valid_section()
    plan = plan.model_copy(update={"required_sources": ["rag_evidence"]})
    package = SectionEvidencePackage(
        section_key="overview",
        missing_requirements=[
            {
                "requirement_type": "missing_document_evidence",
                "requirement_id": "overview:rag_evidence",
                "section_key": "overview",
                "message": "缺少知识库证据",
                "resolution": "waiting_user",
            }
        ],
    )
    content = ReportContentIR(
        section_key="overview",
        title="项目概况",
        blocks=[
            ContentBlock(block_type="heading", text="项目概况"),
            ContentBlock(
                block_type="note",
                text="【待补充】缺少知识库证据",
                metadata={"placeholder": True},
            ),
        ],
    )

    result = SectionValidator().validate(plan, package, content)

    assert result.status == "waiting_user"
    assert any(issue.code == "unresolved_placeholder" for issue in result.issues)


def test_cross_section_validator_rejects_fact_conflict_and_unknown_refs() -> None:
    source = SourceRef(source_type="data_query", source_id="result-1")
    content = ReportContentIR(
        section_key="summary",
        title="摘要",
        blocks=[
            ContentBlock(block_type="heading", text="摘要"),
            ContentBlock(
                block_type="figure_ref",
                ref_key="figure-missing",
                text="未登记图件",
                source_refs=[source],
            ),
        ],
    )
    review = SectionReview(section_key="summary", content=content)

    result = CrossSectionValidator().validate(
        [review],
        [_fact(15, "result-1"), _fact(14, "historical-report")],
        known_figure_keys={"figure-real"},
    )

    assert result.valid is False
    assert result.status == "source_conflict"
    assert any(issue.code == "source_conflict" for issue in result.issues)
    assert any(issue.code == "missing_figure_reference" for issue in result.issues)
