"""Generate a real Hongya report from project, query, RAG and GIS sources."""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings  # noqa: E402
from app.reporting.api_service import ReportAgentService  # noqa: E402
from app.reporting.composers import MapFigureComposer, MapFigureRequest  # noqa: E402
from app.reporting.domain import ReportFact, ReportTable, SourceRef  # noqa: E402
from app.reporting.registries import (  # noqa: E402
    ArtifactRegistry,
    EvidenceRecord,
    EvidenceRegistry,
    RegisteredArtifact,
    SourceSnapshot,
)
from app.reporting.resolvers import (  # noqa: E402
    DataResolver,
    ProjectContextResolver,
    RAGEvidenceResolver,
    WorkflowArtifactResolver,
)
from app.reporting.runtime import PostgresReportRuntimeRepository  # noqa: E402
from app.reporting.section_generator import SectionEvidencePackage  # noqa: E402
from app.schemas.reporting import ReportGenerateRequest, ReportPlanRequest  # noqa: E402
from app.workflow.artifacts import ArtifactStore  # noqa: E402
from app.workflow.persistence import WorkflowPersistence  # noqa: E402

PROJECT_ID = "project_hongya_geohazard"
USER_ID = "admin"
KNOWLEDGE_BASE_ID = "kb_hongya_geohazard"
WORKFLOW_RUN_ID = "workflow_run_73a9bcc10a39404d"
WORKFLOW_ARTIFACT_ID = "artifact_c708c0fc71214271ba92c8dc0bed350f"
SCENARIO_ROOT = Path(__file__).resolve().parents[2] / "data" / "sichuan_hongya_geohazard_closure"
EVIDENCE_FILE = SCENARIO_ROOT / "metadata" / "hongya_report_run.json"


def _source_ref(value: SourceRef | None) -> SourceRef:
    if value is None:
        raise RuntimeError("real resolver returned no SourceRef")
    return value


def _fact(
    report_version_id: str,
    section_key: str,
    key: str,
    value: object,
    ref: SourceRef,
) -> ReportFact:
    return ReportFact(
        report_version_id=report_version_id,
        section_id=section_key,
        fact_key=key,
        value=value,
        value_type="number" if isinstance(value, (int, float)) else "text",
        source_type=ref.source_type,  # type: ignore[arg-type]
        source_ref=ref,
    )


def _table(report_version_id: str, result: dict, ref: SourceRef) -> ReportTable:
    rows = [
        {key: value for key, value in dict(row).items() if key not in {"geom", "geometry"}}
        for row in result.get("rows", [])
    ]
    names = [str(item.get("name") or "") for item in result.get("columns", [])]
    if not names and rows:
        names = list(rows[0])
    return ReportTable(
        report_version_id=report_version_id,
        table_key="hazard_inventory",
        title="洪雅县地质灾害隐患点统计",
        columns=[{"name": name} for name in names if name],
        rows=rows,
        source_refs=[ref],
        section_key="conclusion",
    )


def _evidence_records(resolution) -> list[EvidenceRecord]:
    registry = EvidenceRegistry()
    for citation in resolution.citations:
        citation_id = str(citation.get("citation_id") or "")
        document_id = str(citation.get("document_id") or "")
        chunk_id = str(citation.get("chunk_id") or "")
        evidence = next(
            (
                item
                for item in resolution.evidences
                if item.get("document_id") == document_id and item.get("chunk_id") == chunk_id
            ),
            None,
        )
        source_ref = next(
            (item for item in resolution.source_refs if item.source_id == citation_id), None
        )
        if not citation_id or not document_id or not chunk_id or evidence is None:
            raise RuntimeError("RAG citation is not backed by matching evidence")
        outcome = registry.register(citation, evidence, _source_ref(source_ref))
        if outcome.status not in {"registered", "duplicate"}:
            raise RuntimeError(f"citation registry rejected {citation_id}: {outcome}")
    return registry.all()


def _evidence_numeric_facts(
    report_version_id: str, records: list[EvidenceRecord]
) -> list[ReportFact]:
    """Register numeric literals that are quoted from the real RAG evidence."""

    date_pattern = re.compile(r"(?<![A-Za-z0-9_.-])\d{4}-\d{1,2}-\d{1,2}(?![A-Za-z0-9_.-])")
    number_pattern = re.compile(
        r"(?<![A-Za-z0-9_.-])[-+]?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?"
    )
    facts: list[ReportFact] = []
    for record in records:
        content = str(record.evidence.get("content") or "")
        literals = date_pattern.findall(content) or number_pattern.findall(content)
        for index, literal in enumerate(dict.fromkeys(literals)):
            if date_pattern.fullmatch(literal):
                value: object = literal
                value_type = "date"
            else:
                clean_literal = literal.replace(",", "")
                value = float(clean_literal) if "." in literal else int(clean_literal)
                value_type = "number"
            facts.append(
                ReportFact(
                    report_version_id=report_version_id,
                    section_id="survey",
                    fact_key=f"rag_numeric_{record.citation_id}_{index}",
                    value=value,
                    value_type=value_type,
                    source_type="rag_evidence",
                    source_ref=record.source_ref,
                    validation={"internal_only": True, "derived_from": record.citation_id},
                )
            )
    return facts


def _package(
    section_key: str,
    *,
    facts: list[ReportFact] | None = None,
    results: list[dict] | None = None,
    evidence: list[EvidenceRecord] | None = None,
    artifacts: list[RegisteredArtifact] | None = None,
    figures: list[RegisteredArtifact] | None = None,
    tables: list[ReportTable] | None = None,
    query_refs: list[SourceRef] | None = None,
    extra_refs: list[SourceRef] | None = None,
) -> SectionEvidencePackage:
    facts = facts or []
    results = results or []
    evidence = evidence or []
    artifacts = artifacts or []
    figures = figures or []
    tables = tables or []
    query_refs = query_refs or []
    refs = [
        *(extra_refs or []),
        *(item.source_ref for item in facts),
        *(item.source_ref for item in evidence),
        *(item.source_ref for item in artifacts),
        *(item.source_ref for item in figures),
        *query_refs,
        *(ref for table in tables for ref in table.source_refs),
    ]
    return SectionEvidencePackage(
        section_key=section_key,
        project_facts=facts,
        query_results=results,
        query_source_refs=query_refs,
        rag_evidence=evidence,
        citations=evidence,
        workflow_artifacts=artifacts,
        figures=figures,
        tables=[table.model_dump(mode="json") for table in tables],
        table_source_refs=[ref for table in tables for ref in table.source_refs],
        source_refs=refs,
    )


def _resolve_artifact() -> RegisteredArtifact:
    persistence = WorkflowPersistence(settings.database_url)
    resolved = WorkflowArtifactResolver(
        database_url=settings.database_url,
        persistence=persistence,
        artifact_store=ArtifactStore(Path(settings.workflow_artifact_root)),
    ).resolve(WORKFLOW_ARTIFACT_ID, project_id=PROJECT_ID, expected_type="vector")
    if resolved.status != "resolved" or resolved.source_ref is None:
        raise RuntimeError(f"workflow artifact did not resolve: {resolved}")
    registry = ArtifactRegistry()
    outcome = registry.register(
        resolved.artifact,
        resolved.source_ref,
        managed_path=resolved.managed_path,
    )
    if outcome.status not in {"registered", "duplicate"}:
        raise RuntimeError(f"workflow artifact registry rejected output: {outcome}")
    artifact = registry.get(WORKFLOW_ARTIFACT_ID)
    if artifact is None:
        raise RuntimeError("workflow artifact registry returned no artifact")
    return artifact


async def _run() -> dict[str, object]:
    database_url = settings.report_database_url or settings.database_url
    persistence = WorkflowPersistence(database_url)
    context_resolution = ProjectContextResolver(
        database_url=database_url,
        workflow_persistence=persistence,
    ).resolve(PROJECT_ID, user_id=USER_ID, permissions=("admin",))
    if context_resolution.status != "resolved" or context_resolution.context is None:
        raise RuntimeError(f"project context did not resolve: {context_resolution}")
    context = context_resolution.context
    project_ref = _source_ref(context.source_refs[0] if context.source_refs else None)

    data_resolution = await DataResolver().resolve(
        "统计洪雅县地质灾害隐患点数量",
        project_id=PROJECT_ID,
        user_id=USER_ID,
        task_id="hongya-report-data",
        permissions=("admin",),
    )
    if data_resolution.status != "resolved" or data_resolution.source_ref is None:
        raise RuntimeError(f"data.query did not resolve: {data_resolution}")
    data_result = data_resolution.result
    rows = data_result.get("rows", [])
    if not rows or "count" not in rows[0]:
        raise RuntimeError(f"data.query returned no count fact: {data_result}")
    count = rows[0]["count"]

    rag_resolution = await RAGEvidenceResolver().resolve(
        "地质灾害预防与隐患点治理",
        project_id=PROJECT_ID,
        user_id=USER_ID,
        task_id="hongya-report-rag",
        permissions=("admin",),
        knowledge_base_ids=(KNOWLEDGE_BASE_ID,),
    )
    if rag_resolution.status != "resolved":
        raise RuntimeError(f"rag.search did not resolve: {rag_resolution}")
    evidence = _evidence_records(rag_resolution)
    workflow_artifact = _resolve_artifact()

    service = ReportAgentService(database_url=database_url)
    plan = service.plan(
        ReportPlanRequest(
            report_type="hidden_hazard_survey",
            project_id=PROJECT_ID,
            user_request="生成洪雅县地质灾害隐患点风险评估与治理优先级报告",
            template_id="system_hidden_hazard_survey",
            template_version=1,
            available_sources=[
                "project_metadata",
                "data_query",
                "rag_evidence",
                "workflow_artifact",
            ],
            available_artifacts=["hazard_map"],
            available_tables=["hazard_inventory"],
        ),
        user_id=USER_ID,
        permissions=("admin",),
    )
    if plan.get("status") != "planned" or plan.get("missingRequirements"):
        raise RuntimeError(f"report plan has unresolved requirements: {plan}")

    version_id = str(plan["reportVersionId"])
    source_snapshot = SourceSnapshot.capture(
        snapshot_id=f"snapshot_hongya_{version_id}",
        project_id=PROJECT_ID,
        template_ref=SourceRef(
            source_type="template_version",
            source_id="system_hidden_hazard_survey:v1",
            source_version="1",
            permission_context=f"project:{PROJECT_ID}",
        ),
        project_metadata_ref=project_ref,
        knowledge_base_refs=[
            SourceRef(
                source_type="knowledge_base",
                source_id=KNOWLEDGE_BASE_ID,
                permission_context=f"project:{PROJECT_ID}",
            )
        ],
        data_query_refs=[data_resolution.source_ref],
        workflow_artifact_refs=[workflow_artifact.source_ref],
    )
    with persistence.session_factory() as session:
        from app.db.models import ReportVersion

        version = session.get(ReportVersion, version_id)
        if version is None:
            raise RuntimeError(f"report version not found: {version_id}")
        version.source_snapshot_json = source_snapshot.model_dump(mode="json")
        session.commit()

    map_result = MapFigureComposer(ArtifactStore(Path(settings.workflow_artifact_root))).compose(
        MapFigureRequest(
            figure_key="hazard_map",
            title="洪雅县中型隐患点 500 米治理优先区",
            project_id=PROJECT_ID,
            report_run_id=f"plan_{version_id}",
            source_artifact=workflow_artifact,
            show_north_arrow=True,
        )
    )
    if map_result.status != "resolved" or map_result.artifact is None:
        raise RuntimeError(f"real workflow map composition failed: {map_result}")
    table = _table(version_id, data_result, data_resolution.source_ref)
    count_fact = _fact(
        version_id,
        "hazards",
        "hazard_point_count",
        count,
        data_resolution.source_ref,
    )
    project_fact = _fact(version_id, "overview", "project_name", context.name, project_ref)
    packages = {
        "overview": _package("overview", facts=[project_fact], extra_refs=[project_ref]),
        "survey": _package(
            "survey",
            facts=_evidence_numeric_facts(version_id, evidence),
            evidence=evidence,
        ),
        "hazards": _package(
            "hazards",
            facts=[count_fact],
            results=[data_result],
            query_refs=[data_resolution.source_ref],
        ),
        "assessment": _package(
            "assessment",
            artifacts=[workflow_artifact],
            figures=[map_result.artifact],
        ),
        "conclusion": _package(
            "conclusion",
            facts=[count_fact],
            results=[data_result],
            tables=[table],
            query_refs=[data_resolution.source_ref],
        ),
    }
    generated = service.generate(
        ReportGenerateRequest(
            plan_id=str(plan["planId"]),
            report_id=str(plan["reportId"]),
            project_id=PROJECT_ID,
            packages={key: value.model_dump(mode="json") for key, value in packages.items()},
        ),
        user_id=USER_ID,
        permissions=("admin",),
    )
    run_id = str(generated["runId"])
    repository = PostgresReportRuntimeRepository(database_url)
    deadline = time.monotonic() + 180
    resume_count = 0
    while time.monotonic() < deadline:
        run = repository.get_run(run_id)
        if run is None:
            raise RuntimeError(f"report run disappeared: {run_id}")
        sections = repository.list_section_runs(run_id)
        if run.status in {"completed", "failed", "cancelled", "waiting_user", "waiting_dependency"}:
            break
        if run.status != "planning" and any(item.status == "pending" for item in sections):
            if not any(item.status in {"ready", "generating"} for item in sections):
                service.resume(run_id)
                resume_count += 1
        time.sleep(1)
    else:
        raise TimeoutError(f"report run did not finish: {run_id}")

    run = repository.get_run(run_id)
    if run is None or run.status != "completed":
        raise RuntimeError(f"report run did not complete: {run}")
    docx = service.export(run_id, "docx", user_id=USER_ID, permissions=("admin",))
    if docx.get("status") != "success":
        raise RuntimeError(f"DOCX export failed: {docx}")
    detail = service.get_run_detail(run_id)
    result = {
        "project_id": PROJECT_ID,
        "report_type": "hidden_hazard_survey",
        "plan_id": plan["planId"],
        "report_id": plan["reportId"],
        "run_id": run_id,
        "run_status": run.status,
        "resume_count": resume_count,
        "data_query_result_id": data_resolution.source_ref.source_id,
        "data_query_count": count,
        "citation_count": len(evidence),
        "workflow_run_id": WORKFLOW_RUN_ID,
        "workflow_artifact_id": WORKFLOW_ARTIFACT_ID,
        "map_figure_artifact_id": map_result.artifact.artifact_id,
        "docx": docx,
        "detail": detail,
        "source_snapshot": source_snapshot.model_dump(mode="json"),
    }
    EVIDENCE_FILE.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    import asyncio

    print(json.dumps(asyncio.run(_run()), ensure_ascii=False, indent=2, default=str))
