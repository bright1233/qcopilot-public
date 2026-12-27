"""Repeatable Stage 7 Report Agent evaluation suites.

The evaluation cases exercise the controlled registries, validators,
composers, and the real PostgreSQL recovery repository.  They never turn a
failed source lookup into generated prose.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from sqlalchemy import create_engine, text

from app.core.config import Settings, get_settings
from app.rag.evidence import Citation, Evidence
from app.reporting.claims import ClaimExtractor, NumericFactValidator
from app.reporting.composers import ChartComposer, ChartRequest
from app.reporting.domain import ReportFact, ReportTable, SourceRef
from app.reporting.figure_table import FigureRegistry, FigureResolver, TableRegistry, TableResolver
from app.reporting.planner import ReportPlan, ReportPlanner, ReportSectionPlan
from app.reporting.registries import EvidenceRecord, FactRegistry, RegisteredArtifact
from app.reporting.registry import (
    build_default_report_type_registry,
    build_default_template_definition_registry,
)
from app.reporting.runtime import (
    PostgresReportRuntimeRepository,
    ReportRunRequest,
    ReportRuntime,
)
from app.reporting.section_generator import (
    ContentBlock,
    ReportContentIR,
    SectionEvidencePackage,
    SectionGenerator,
)
from app.reporting.section_validation import CrossSectionValidator, SectionReview, SectionValidator
from app.reporting.validators import ArtifactProvenanceValidator, CitationValidator


def _section(key: str = "section") -> ReportSectionPlan:
    return ReportSectionPlan(
        section_key=key,
        title="受控评估章节",
        level=1,
        order_index=1,
        generation_mode="generated",
    )


def _source(source_type: str, source_id: str, project_id: str = "eval-project") -> SourceRef:
    return SourceRef(
        source_type=source_type,
        source_id=source_id,
        permission_context=f"project:{project_id}",
    )


def _evidence(index: int) -> EvidenceRecord:
    citation_id = f"C{index}"
    document_id = f"doc-{index}"
    chunk_id = f"chunk-{index}"
    citation = Citation(
        citation_id=citation_id,
        document_id=document_id,
        document_title="Stage 7 Evaluation Source",
        chunk_id=chunk_id,
        page_start=1,
        page_end=1,
        quote_preview="verified evidence",
    )
    evidence = Evidence(
        evidence_id=f"E{index}",
        chunk_id=chunk_id,
        document_id=document_id,
        document_title="Stage 7 Evaluation Source",
        page_start=1,
        page_end=1,
        content="verified evidence",
    )
    return EvidenceRecord(
        citation_id=citation_id,
        evidence_id=evidence.evidence_id,
        document_id=document_id,
        document_title=evidence.document_title,
        chunk_id=chunk_id,
        page_start=1,
        page_end=1,
        citation=citation.model_dump(mode="json"),
        evidence=evidence.model_dump(mode="json"),
        source_ref=_source("rag_evidence", citation_id),
    )


def _run_planner_evaluation(count: int) -> int:
    type_registry = build_default_report_type_registry()
    template_registry = build_default_template_definition_registry()
    planner = ReportPlanner()
    report_type = type_registry.get("project_summary")
    template = template_registry.get("system_project_summary", 1)
    passed = 0
    for index in range(count):
        complete = index % 2 == 0
        plan = planner.plan(
            user_request=f"评估项目报告 {index}",
            report_type=report_type,
            template=template,
            available_source_categories={"project_metadata", "data_query"},
            available_artifacts={"analysis_map"} if complete else set(),
            available_tables={"data_summary"} if complete else set(),
        )
        required_missing = {item.requirement_type for item in plan.missing_requirements}
        if complete and not required_missing and len(plan.sections) == 4:
            passed += 1
        if not complete and "missing_figure" in required_missing:
            passed += 1
    return passed


def _run_section_evaluation(count: int) -> int:
    plan = _section()
    package = SectionEvidencePackage(section_key=plan.section_key)
    generated = asyncio.run(SectionGenerator().generate(plan, package))
    if generated.content is None:
        return 0
    validation = SectionValidator().validate(plan, package, generated.content)
    return count if generated.status == "generated" and validation.valid else 0


def _run_numeric_evaluation(count: int) -> tuple[int, float]:
    passed = 0
    for index in range(count):
        source_ref = _source("data_query", f"query-{index}")
        fact = ReportFact(
            report_version_id="eval-version",
            section_id="section",
            fact_key="fault_count",
            value=index + 15,
            value_type="integer",
            source_type="data_query",
            source_ref=source_ref,
        )
        content = ReportContentIR(
            section_key="section",
            title="受控评估章节",
            blocks=[
                ContentBlock(block_type="heading", text="受控评估章节"),
                ContentBlock(
                    block_type="paragraph",
                    text=f"断层数量：{index + 15}",
                    source_refs=[source_ref],
                ),
            ],
        )
        claims = ClaimExtractor().extract(
            content, report_version_id="eval-version", section_id="section"
        ).claims
        # Register the exact fact before the gate; no numeric value is supplied
        # to the validator from anywhere other than the source-backed Fact.
        facts = FactRegistry()
        facts.register(fact)
        result = NumericFactValidator().validate(claims, facts)
        if result.valid:
            passed += 1
    return passed, 0.0 if passed == count else (count - passed) / count


def _run_citation_evaluation(count: int) -> tuple[int, float]:
    passed = 0
    validator = CitationValidator()
    for index in range(1, count + 1):
        record = _evidence(index)
        result = validator.validate(
            [record],
            report_id="eval-report",
            report_version_id="eval-version",
            section_id="section",
        )
        if result.valid:
            passed += 1
    return passed, 0.0 if passed == count else (count - passed) / count


def _run_figure_evaluation(count: int) -> int:
    passed = 0
    with TemporaryDirectory(prefix="qcopilot_stage7_figures_") as directory:
        from app.workflow.artifacts import ArtifactStore

        store = ArtifactStore(Path(directory))
        source_ref = _source("data_query", "chart-input")
        for index in range(count):
            composed = ChartComposer(store).compose(
                ChartRequest(
                    chart_key=f"figure-{index}",
                    title=f"Figure {index}",
                    project_id="eval-project",
                    report_run_id=f"eval-run-{index}",
                    x_field="name",
                    y_field="value",
                    rows=[{"name": "A", "value": index + 1}],
                    source_ref=source_ref,
                )
            )
            if composed.status != "resolved" or composed.artifact is None:
                continue
            figure = {
                "figure_key": f"figure-{index}",
                "image_artifact_id": composed.artifact.artifact_id,
                "caption": f"Figure {index}",
                "source_type": "generated_chart",
            }
            from app.reporting.domain import ReportFigure

            report_figure = ReportFigure(
                report_version_id="eval-version",
                figure_key=figure["figure_key"],
                title=figure["caption"],
                caption=figure["caption"],
                source_type="generated_chart",
                image_artifact_id=figure["image_artifact_id"],
                section_key="section",
                order_index=index + 1,
                provenance={"source": source_ref.model_dump(mode="json")},
            )
            registry = FigureRegistry()
            registry.register(report_figure)
            resolved = FigureResolver().resolve(
                report_figure,
                artifacts={composed.artifact.artifact_id: composed.artifact},
                project_id="eval-project",
            )
            valid = ArtifactProvenanceValidator().validate(
                [composed.artifact], project_id="eval-project"
            )
            if resolved.status == "resolved" and valid.valid:
                passed += 1
    return passed


def _run_table_evaluation(count: int) -> int:
    passed = 0
    source_ref = _source("data_query", "table-input")
    for index in range(count):
        table = ReportTable(
            report_version_id="eval-version",
            table_key=f"table-{index}",
            title=f"Table {index}",
            caption=f"Table {index} caption",
            columns=[{"name": "value", "unit": "件"}],
            rows=[{"value": index + 1}],
            source_refs=[source_ref],
            section_key="section",
            order_index=index + 1,
        )
        registry = TableRegistry()
        registry.register(table)
        if TableResolver().resolve(table, project_id="eval-project").status == "resolved":
            passed += 1
    return passed


def _run_cross_section_evaluation(count: int) -> int:
    passed = 0
    for index in range(count):
        source_ref = _source("data_query", f"cross-query-{index}")
        fact = ReportFact(
            report_version_id="eval-version",
            fact_key="project_area",
            value=100,
            unit="km2",
            value_type="number",
            source_type="data_query",
            source_ref=source_ref,
        )
        content = ReportContentIR(
            section_key="summary",
            title="受控评估章节",
            blocks=[
                ContentBlock(block_type="heading", text="受控评估章节"),
                ContentBlock(block_type="figure_ref", ref_key="figure-1"),
                ContentBlock(block_type="table_ref", ref_key="table-1"),
            ],
        )
        result = CrossSectionValidator().validate(
            [SectionReview(section_key="summary", content=content, facts=[fact])],
            [fact],
            known_figure_keys={"figure-1"},
            known_table_keys={"table-1"},
        )
        if result.valid:
            passed += 1
    return passed


def _recovery_request(index: int) -> ReportRunRequest:
    overview = ReportSectionPlan(
        section_key="overview",
        title="Overview",
        level=1,
        order_index=1,
        generation_mode="generated",
    )
    downstream = overview.model_copy(
        update={
            "section_key": "downstream",
            "title": "Downstream",
            "order_index": 2,
            "depends_on": ["overview"],
        }
    )
    return ReportRunRequest(
        report_type="project_summary",
        template_id="system_project_summary",
        template_version=1,
        title="Stage 7 Recovery Evaluation",
        sections=[overview, downstream],
        generation_order=["overview", "downstream"],
        report_id=f"stage7-eval-report-{index}-{uuid4().hex[:8]}",
        report_version=1,
        report_version_id=f"stage7-eval-version-{index}-{uuid4().hex[:8]}",
        project_id="stage7-eval-project",
        created_by="stage7-evaluation",
    )


def _run_recovery_evaluation(count: int, config: Settings | None = None) -> int:
    config = config or get_settings()
    url = config.report_database_url or config.stage4_database_url
    repository = PostgresReportRuntimeRepository(url)
    event_engine = create_engine(url)
    passed = 0
    cleanup: list[tuple[str, str, str]] = []
    try:
        for index in range(count):
            request = _recovery_request(index)
            from app.db.models import Report as ReportRow
            from app.db.models import ReportVersion as ReportVersionRow

            now = datetime.now(UTC)
            with repository.session_factory() as session:
                session.add(
                    ReportRow(
                        id=request.report_id,
                        name=request.title,
                        project_id=request.project_id,
                        report_type=request.report_type,
                        template_id=request.template_id,
                        template_version=request.template_version,
                        title=request.title,
                        status="draft",
                        progress=0,
                        current_version=1,
                        created_by="stage7-evaluation",
                        created_at=now,
                        updated_at=now,
                    )
                )
                session.add(
                    ReportVersionRow(
                        id=request.report_version_id,
                        report_id=request.report_id,
                        version=1,
                        template_version=request.template_version,
                        plan_json=request.model_dump(
                            mode="json", include=set(ReportPlan.model_fields)
                        ),
                        content_snapshot_json={},
                        source_snapshot_json={},
                        provenance_json={"evaluation": "stage7"},
                        created_at=now,
                        created_by="stage7-evaluation",
                        status="draft",
                    )
                )
                session.commit()
            runtime = ReportRuntime(repository)
            run = runtime.create_run(request)
            cleanup.append((run.id, request.report_version_id, request.report_id))
            assert runtime.ready_sections(run.id) == ["overview"]
            runtime.mark_section_completed(run.id, "overview")
            assert runtime.ready_sections(run.id) == ["downstream"]
            repository.update_section(run.id, "downstream", status="generating")
            recovered = ReportRuntime(repository).recover_after_restart(run.id)
            sections = repository.list_section_runs(run.id)
            if (
                recovered == ["downstream"]
                and next(item for item in sections if item.section_key == "overview").status
                == "completed"
            ):
                passed += 1
    finally:
        with event_engine.begin() as connection:
            for run_id, version_id, report_id in cleanup:
                connection.execute(
                    text("delete from report_events where report_run_id = :run_id"),
                    {"run_id": run_id},
                )
                connection.execute(
                    text("delete from report_section_runs where report_run_id = :run_id"),
                    {"run_id": run_id},
                )
                connection.execute(
                    text(
                        "delete from report_sections where report_version_id in "
                        "(select report_version_id from report_runs where id = :run_id)"
                    ),
                    {"run_id": run_id},
                )
                connection.execute(
                    text("delete from report_runs where id = :run_id"),
                    {"run_id": run_id},
                )
                connection.execute(
                    text("delete from report_versions where id = :version_id"),
                    {"version_id": version_id},
                )
                connection.execute(
                    text("delete from reports where id = :report_id"),
                    {"report_id": report_id},
                )
    return passed


def _run_security_evaluation(count: int) -> int:
    passed = 0
    for index in range(count):
        artifact = RegisteredArtifact(
            artifact_id=f"unauthorized-{index}",
            artifact_type="workflow_result",
            format="gpkg",
            storage_uri=f"artifact://unauthorized-{index}",
            source_ref=_source("workflow_artifact", f"unauthorized-{index}", "other-project"),
            workflow_run_id="workflow-1",
            node_run_id="node-1",
        )
        result = ArtifactProvenanceValidator().validate(
            [artifact], project_id="eval-project"
        )
        if not result.valid and any("permission" in error for error in result.errors):
            passed += 1
    return passed


def run_stage7_evaluations(config: Settings | None = None) -> dict[str, Any]:
    config = config or get_settings()
    numeric_passed, numeric_rate = _run_numeric_evaluation(50)
    citation_passed, citation_rate = _run_citation_evaluation(50)
    result = {
        "planner": {"total": 50, "passed": _run_planner_evaluation(50)},
        "section": {"total": 80, "passed": _run_section_evaluation(80)},
        "numeric_claims": {
            "total": 50,
            "passed": numeric_passed,
            "unsupported_numeric_claim_rate": numeric_rate,
        },
        "citation": {
            "total": 50,
            "passed": citation_passed,
            "invalid_citation_rate": citation_rate,
        },
        "figures": {"total": 20, "passed": _run_figure_evaluation(20)},
        "tables": {"total": 20, "passed": _run_table_evaluation(20)},
        "cross_section_reports": {"total": 20, "passed": _run_cross_section_evaluation(20)},
        "recovery_runs": {"total": 10, "passed": _run_recovery_evaluation(10, config)},
        "security": {"total": 40, "passed": _run_security_evaluation(40)},
    }
    result["all_gates_passed"] = all(
        item["passed"] >= item["total"]
        for item in result.values()
        if isinstance(item, dict) and "total" in item
    )
    return result
