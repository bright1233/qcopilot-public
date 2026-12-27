"""Run real Stage 7.5 Report Agent E2E flows against PostgreSQL and Celery.

The script intentionally composes inputs only from the existing QCopilot
resolvers.  It does not provide report text, facts, citations, or GIS outputs
as fixtures; all of those values come from the live Stage 4/5/6 boundaries.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from run_windows import load_env_file  # noqa: E402

ENV_FILE = Path(os.environ.get("QCOPILOT_STAGE75_ENV_FILE", str(BACKEND_ROOT / ".env.production")))
load_env_file(str(ENV_FILE))

from app.core.config import get_settings  # noqa: E402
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

PROJECT_ID = "project_001"
USER_ID = "stage75-user-a"
KNOWLEDGE_BASE_ID = "kb_stage75_project_a"
runtime_settings = get_settings(str(ENV_FILE))
DATABASE_URL = os.environ.get("DATABASE_URL", runtime_settings.database_url)
ARTIFACT_ROOT = Path(
    os.environ.get(
        "QCOPILOT_ARTIFACT_ROOT",
        runtime_settings.workflow_artifact_root
        or str(Path(__file__).resolve().parents[2] / "runtime/stage75/artifacts"),
    )
)
EVIDENCE_ROOT = Path(__file__).resolve().parents[2] / "runtime" / "stage75" / "evidence"
PERMISSIONS = [f"project:{PROJECT_ID}", f"knowledge_base:{KNOWLEDGE_BASE_ID}"]


def _source_ref(value: SourceRef | None) -> SourceRef:
    if value is None:
        raise RuntimeError("real resolver returned no SourceRef")
    return value


async def _resolve_sources() -> dict[str, Any]:
    persistence = WorkflowPersistence(DATABASE_URL)
    context_resolution = ProjectContextResolver(
        database_url=DATABASE_URL,
        workflow_persistence=persistence,
    ).resolve(PROJECT_ID, user_id=USER_ID, permissions=PERMISSIONS)
    if context_resolution.status != "resolved" or context_resolution.context is None:
        raise RuntimeError(f"real project context did not resolve: {context_resolution}")
    context = context_resolution.context
    project_ref = _source_ref(context.source_refs[0] if context.source_refs else None)

    data_queries = {
        "samples": "统计化探样品数量",
        "faults": "统计断层数量",
        "predictions": "列出所有预测区",
        "au": "查询Au大于100ppb的化探点",
    }
    data: dict[str, Any] = {}
    data_resolver = DataResolver()
    for key, query in data_queries.items():
        result = await data_resolver.resolve(
            query,
            project_id=PROJECT_ID,
            user_id=USER_ID,
            task_id=f"stage75-report-data-{key}",
            permissions=PERMISSIONS,
        )
        if result.status != "resolved" or result.result is None or result.source_ref is None:
            raise RuntimeError(f"real data.query did not resolve for {key}: {result}")
        data[key] = result

    rag: dict[str, Any] = {}
    rag_resolver = RAGEvidenceResolver()
    for index, query in enumerate(
        ("隐蔽致灾因素", "边坡稳定性", "软弱夹层", "排水维护", "高陡边坡"), start=1
    ):
        result = await rag_resolver.resolve(
            query,
            project_id=PROJECT_ID,
            user_id=USER_ID,
            task_id=f"stage75-report-rag-{index}",
            permissions=PERMISSIONS,
            knowledge_base_ids=[KNOWLEDGE_BASE_ID],
        )
        if result.status != "resolved":
            raise RuntimeError(f"real rag.search did not resolve for {query}: {result}")
        rag[query] = _evidence_records(result.citations, result.evidences)

    workflow_resolver = WorkflowArtifactResolver(
        database_url=DATABASE_URL,
        persistence=persistence,
        artifact_store=ArtifactStore(ARTIFACT_ROOT),
    )
    workflow_snapshot: dict[str, Any] | None = None
    workflow_artifact_runs: dict[str, str] = {}
    artifacts: dict[str, RegisteredArtifact] = {}
    resolution_failures: list[str] = []
    snapshots = persistence.list_run_snapshots(PROJECT_ID)
    # A report may consume outputs from separate completed workflows.  Do not
    # assume buffer and slope were published by one historical run; that made
    # the probe depend on an expired, stage-specific fixture.
    selected_snapshots: dict[str, dict[str, Any]] = {}
    selected_artifacts: dict[str, RegisteredArtifact] = {}
    for snapshot in reversed(snapshots):
        if snapshot.get("run", {}).get("status") != "completed":
            continue
        for item in snapshot.get("artifacts", []):
            metadata = item.get("metadata") or {}
            provenance = metadata.get("provenance") or {}
            tool_name = str(provenance.get("tool_name") or "")
            if (
                tool_name not in {"vector.buffer", "raster.slope"}
                or tool_name in selected_snapshots
            ):
                continue
            artifact_id = str(item["id"])
            resolved = workflow_resolver.resolve(artifact_id, project_id=PROJECT_ID)
            if resolved.status != "resolved" or resolved.source_ref is None:
                resolution_failures.append(f"{artifact_id}: {resolved.status}")
                continue
            key = "vector_buffer" if tool_name == "vector.buffer" else "slope_raster"
            registered = ArtifactRegistry()
            registration = registered.register(
                resolved.artifact,
                resolved.source_ref,
                managed_path=resolved.managed_path,
            )
            if registration.status not in {"registered", "duplicate"}:
                resolution_failures.append(f"{artifact_id}: registry_{registration.status}")
                continue
            stored = registered.get(artifact_id)
            if stored is None:
                resolution_failures.append(f"{artifact_id}: registry_missing")
                continue
            selected_snapshots[tool_name] = snapshot
            selected_artifacts[key] = stored
        if len(selected_artifacts) == 2:
            break
    if len(selected_artifacts) == 2:
        artifacts = selected_artifacts
        # Keep the latest selected run as the primary run for backwards
        # compatible evidence fields; the per-artifact run IDs are explicit.
        workflow_snapshot = max(
            selected_snapshots.values(),
            key=lambda value: value.get("run", {}).get("created_at") or "",
        )
        workflow_artifact_runs = {
            key: selected_snapshots[tool]["run"]["id"]
            for key, tool in (("vector_buffer", "vector.buffer"), ("slope_raster", "raster.slope"))
        }
    if workflow_snapshot is None:
        detail = ", ".join(resolution_failures[-4:])
        raise RuntimeError(
            "no completed real slope Workflow Artifact run with healthy vector.buffer "
            f"and raster.slope outputs was found{': ' + detail if detail else ''}"
        )

    return {
        "context": context,
        "project_ref": project_ref,
        "data": data,
        "rag": rag,
        "workflow_snapshot": workflow_snapshot,
        "workflow_artifact_runs": workflow_artifact_runs,
        "artifacts": artifacts,
    }


def _evidence_records(
    citations: list[dict[str, Any]], evidences: list[dict[str, Any]]
) -> list[EvidenceRecord]:
    evidence_registry = EvidenceRegistry()
    for citation in citations:
        match = next(
            (
                item
                for item in evidences
                if item.get("document_id") == citation.get("document_id")
                and item.get("chunk_id") == citation.get("chunk_id")
            ),
            None,
        )
        if match is None:
            raise RuntimeError(f"citation has no matching real evidence: {citation}")
        citation_id = str(citation.get("citation_id") or "")
        source_ref = SourceRef(
            source_type="rag_evidence",
            source_id=citation_id,
            locator=f"{citation['document_id']}#p{citation.get('page_start') or 'unknown'}",
            permission_context=f"project:{PROJECT_ID}",
            metadata={
                "document_id": citation.get("document_id"),
                "document_title": citation.get("document_title"),
                "chunk_id": citation.get("chunk_id"),
                "page_start": citation.get("page_start"),
                "page_end": citation.get("page_end"),
            },
        )
        registration = evidence_registry.register(citation, match, source_ref)
        if registration.status not in {"registered", "duplicate"}:
            raise RuntimeError(f"real citation was rejected: {registration}")
    return evidence_registry.all()


def _fact(
    *,
    report_version_id: str,
    section_id: str,
    key: str,
    value: Any,
    source_type: str,
    source_ref: SourceRef,
    unit: str | None = None,
) -> ReportFact:
    value_type = (
        "number" if isinstance(value, (int, float)) and not isinstance(value, bool) else "text"
    )
    return ReportFact(
        report_version_id=report_version_id,
        section_id=section_id,
        fact_key=key,
        value=value,
        unit=unit,
        value_type=value_type,
        source_type=source_type,  # type: ignore[arg-type]
        source_ref=source_ref,
    )


def _count_fact(report_version_id: str, section_id: str, key: str, result: Any) -> ReportFact:
    rows = result.result.get("rows", [])
    if not rows or "count" not in rows[0]:
        raise RuntimeError(f"real aggregate result has no count row: {result.result}")
    return _fact(
        report_version_id=report_version_id,
        section_id=section_id,
        key=key,
        value=rows[0]["count"],
        unit="个",
        source_type="data_query",
        source_ref=_source_ref(result.source_ref),
    )


def _table(
    *,
    report_version_id: str,
    section_key: str,
    table_key: str,
    result: Any,
) -> ReportTable:
    columns = [
        {"name": str(item.get("name") or "")}
        for item in result.result.get("columns", [])
        if item.get("name") and item.get("name") not in {"geom", "geometry"}
    ]
    rows = [
        {key: value for key, value in dict(row).items() if key not in {"geom", "geometry"}}
        for row in result.result.get("rows", [])
    ]
    spatial = result.result.get("spatial") or {}
    if spatial:
        columns.extend(
            [
                {"name": "geometry_type"},
                {"name": "srid"},
                {"name": "query_bbox"},
            ]
        )
        for row in rows:
            row.update(
                {
                    "geometry_type": spatial.get("geometry_type"),
                    "srid": spatial.get("srid"),
                    "query_bbox": json.dumps(
                        spatial.get("bbox"), ensure_ascii=False, separators=(",", ":")
                    ),
                }
            )
    return ReportTable(
        report_version_id=report_version_id,
        table_key=table_key,
        title=table_key,
        columns=columns,
        rows=rows,
        source_refs=[_source_ref(result.source_ref)],
        section_key=section_key,
    )


def _package(
    section_key: str,
    *,
    facts: list[ReportFact] | None = None,
    results: list[Any] | None = None,
    records: list[EvidenceRecord] | None = None,
    workflow_artifacts: list[RegisteredArtifact] | None = None,
    figures: list[RegisteredArtifact] | None = None,
    tables: list[ReportTable] | None = None,
    extra_source_refs: list[SourceRef] | None = None,
) -> SectionEvidencePackage:
    results = results or []
    records = records or []
    workflow_artifacts = workflow_artifacts or []
    figures = figures or []
    tables = tables or []
    return SectionEvidencePackage(
        section_key=section_key,
        project_facts=facts or [],
        query_results=[result.result for result in results],
        query_source_refs=[_source_ref(result.source_ref) for result in results],
        rag_evidence=records,
        citations=records,
        workflow_artifacts=workflow_artifacts,
        figures=figures,
        tables=[table.model_dump(mode="json") for table in tables],
        table_source_refs=[source_ref for table in tables for source_ref in table.source_refs],
        source_refs=[
            *(extra_source_refs or []),
            *[fact.source_ref for fact in facts or []],
            *[_source_ref(result.source_ref) for result in results],
            *[record.source_ref for record in records],
            *[artifact.source_ref for artifact in workflow_artifacts],
            *[artifact.source_ref for artifact in figures],
            *[source_ref for table in tables for source_ref in table.source_refs],
        ],
    )


def _compose_map(
    raster: RegisteredArtifact,
    *,
    overlay: RegisteredArtifact | None = None,
    figure_key: str,
    report_run_id: str,
    title: str,
) -> RegisteredArtifact:
    result = MapFigureComposer(ArtifactStore(ARTIFACT_ROOT)).compose(
        MapFigureRequest(
            figure_key=figure_key,
            title=title,
            project_id=PROJECT_ID,
            report_run_id=report_run_id,
            source_artifact=raster,
            overlay_artifacts=[overlay] if overlay is not None else [],
            show_north_arrow=True,
        )
    )
    if result.status != "resolved" or result.artifact is None:
        raise RuntimeError(f"MapFigureComposer did not resolve: {result}")
    return result.artifact


def _slope_packages(
    plan: dict[str, Any], sources: dict[str, Any]
) -> dict[str, SectionEvidencePackage]:
    version_id = str(plan["reportVersionId"])
    context = sources["context"]
    project_ref = sources["project_ref"]
    data = sources["data"]
    artifacts = sources["artifacts"]
    geology_records = sources["rag"]["边坡稳定性"]
    project_fact = _fact(
        report_version_id=version_id,
        section_id="overview",
        key="project_name",
        value=context.name,
        source_type="project_metadata",
        source_ref=project_ref,
    )
    samples = _count_fact(version_id, "monitoring", "sample_count", data["samples"])
    faults = _count_fact(version_id, "assessment", "fault_count", data["faults"])
    table = _table(
        report_version_id=version_id,
        section_key="monitoring",
        table_key="monitoring_summary",
        result=data["samples"],
    )
    map_figure = _compose_map(
        artifacts["slope_raster"],
        overlay=artifacts["vector_buffer"],
        figure_key="slope_map",
        report_run_id="stage75-report-e2e1",
        title="边坡坡度分析图（Workflow Artifact 导出）",
    )
    workflow_artifacts = [artifacts["vector_buffer"], artifacts["slope_raster"]]
    return {
        "overview": _package("overview", facts=[project_fact]),
        "geology": _package("geology", records=geology_records),
        "monitoring": _package(
            "monitoring", facts=[samples], results=[data["samples"]], tables=[table]
        ),
        "gis_analysis": _package(
            "gis_analysis",
            workflow_artifacts=workflow_artifacts,
            figures=[map_figure],
        ),
        "assessment": _package(
            "assessment",
            facts=[faults, samples],
            results=[data["faults"], data["samples"]],
            workflow_artifacts=workflow_artifacts,
            figures=[map_figure],
        ),
        "conclusion": _package("conclusion", facts=[project_fact]),
        "abstract": _package("abstract", facts=[project_fact]),
    }


def _project_summary_packages(
    plan: dict[str, Any], sources: dict[str, Any]
) -> dict[str, SectionEvidencePackage]:
    version_id = str(plan["reportVersionId"])
    context = sources["context"]
    project_ref = sources["project_ref"]
    data = sources["data"]
    artifacts = sources["artifacts"]
    project_fact = _fact(
        report_version_id=version_id,
        section_id="overview",
        key="project_name",
        value=context.name,
        source_type="project_metadata",
        source_ref=project_ref,
    )
    sample_fact = _count_fact(version_id, "data_summary", "sample_count", data["samples"])
    summary_table = _table(
        report_version_id=version_id,
        section_key="conclusion",
        table_key="data_summary",
        result=data["samples"],
    )
    map_figure = _compose_map(
        artifacts["slope_raster"],
        overlay=artifacts["vector_buffer"],
        figure_key="analysis_map",
        report_run_id="stage75-report-e2e2",
        title="综合空间分析图（Workflow Artifact 导出）",
    )
    workflow_artifacts = [artifacts["vector_buffer"], artifacts["slope_raster"]]
    records = sources["rag"]["隐蔽致灾因素"]
    return {
        "overview": _package("overview", facts=[project_fact]),
        "data_summary": _package(
            "data_summary",
            facts=[sample_fact],
            results=[data["samples"]],
            records=records,
            extra_source_refs=[project_ref],
        ),
        "analysis": _package(
            "analysis", workflow_artifacts=workflow_artifacts, figures=[map_figure]
        ),
        "conclusion": _package(
            "conclusion", facts=[sample_fact], results=[data["samples"]], tables=[summary_table]
        ),
    }


def _hidden_hazard_packages(
    plan: dict[str, Any], sources: dict[str, Any]
) -> dict[str, SectionEvidencePackage]:
    version_id = str(plan["reportVersionId"])
    context = sources["context"]
    project_ref = sources["project_ref"]
    data = sources["data"]
    artifacts = sources["artifacts"]
    project_fact = _fact(
        report_version_id=version_id,
        section_id="overview",
        key="project_name",
        value=context.name,
        source_type="project_metadata",
        source_ref=project_ref,
    )
    inventory_table = _table(
        report_version_id=version_id,
        section_key="conclusion",
        table_key="hazard_inventory",
        result=data["predictions"],
    )
    map_figure = _compose_map(
        artifacts["slope_raster"],
        overlay=artifacts["vector_buffer"],
        figure_key="hazard_map",
        report_run_id="stage75-report-e2e3",
        title="隐蔽致灾因素空间图（Workflow Artifact 导出）",
    )
    workflow_artifacts = [artifacts["vector_buffer"], artifacts["slope_raster"]]
    records = sources["rag"]["软弱夹层"]
    return {
        "overview": _package("overview", facts=[project_fact]),
        "survey": _package("survey", records=records),
        "hazards": _package("hazards", facts=[project_fact]),
        "assessment": _package(
            "assessment", workflow_artifacts=workflow_artifacts, figures=[map_figure]
        ),
        "conclusion": _package(
            "conclusion", results=[data["predictions"]], tables=[inventory_table]
        ),
    }


def _capture_source_snapshot(plan: dict[str, Any], sources: dict[str, Any]) -> SourceSnapshot:
    context = sources["context"]
    project_files = [
        SourceRef(
            source_type="project_file",
            source_id=str(item["file_id"]),
            locator=f"projects/{PROJECT_ID}/files/{item['file_id']}",
            permission_context=f"project:{PROJECT_ID}",
        )
        for item in context.project_files
        if item.get("file_id")
    ]
    data_refs = [_source_ref(item.source_ref) for item in sources["data"].values()]
    workflow_refs = [item.source_ref for item in sources["artifacts"].values()]
    return SourceSnapshot.capture(
        snapshot_id=f"snapshot_stage75_{plan['reportVersionId']}",
        project_id=PROJECT_ID,
        template_ref=SourceRef(
            source_type="template_version",
            source_id=f"{plan['template_id']}:v{plan['template_version']}",
            source_version=str(plan["template_version"]),
            permission_context=f"project:{PROJECT_ID}",
        ),
        project_metadata_ref=sources["project_ref"],
        knowledge_base_refs=[
            SourceRef(
                source_type="knowledge_base",
                source_id=KNOWLEDGE_BASE_ID,
                permission_context=f"project:{PROJECT_ID}",
            )
        ],
        data_query_refs=data_refs,
        workflow_artifact_refs=workflow_refs,
        project_file_refs=project_files,
    )


def _persist_snapshot(database_url: str, version_id: str, snapshot: SourceSnapshot) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.db.models import ReportVersion
    from app.db.session import build_engine

    factory = sessionmaker(bind=build_engine(database_url), autoflush=False, expire_on_commit=False)
    with factory() as session:
        row = session.get(ReportVersion, version_id)
        if row is None:
            raise RuntimeError(f"report version row is missing: {version_id}")
        row.source_snapshot_json = snapshot.model_dump(mode="json")
        session.commit()


def _plan_report(
    service: ReportAgentService, report_type: str, sources: dict[str, Any]
) -> dict[str, Any]:
    if report_type == "slope_stability":
        request = ReportPlanRequest(
            report_type=report_type,
            project_id=PROJECT_ID,
            user_request="生成脱敏项目 A 边坡稳定性分析报告",
            template_id="system_slope_stability",
            template_version=1,
            available_sources=[
                "project_metadata",
                "data_query",
                "rag_evidence",
                "workflow_artifact",
            ],
            available_artifacts=["slope_map"],
            available_tables=["monitoring_summary"],
        )
    elif report_type == "project_summary":
        request = ReportPlanRequest(
            report_type=report_type,
            project_id=PROJECT_ID,
            user_request="生成脱敏项目 A 综合技术报告",
            template_id="system_project_summary",
            template_version=1,
            available_sources=[
                "project_metadata",
                "data_query",
                "rag_evidence",
                "workflow_artifact",
            ],
            available_artifacts=["analysis_map"],
            available_tables=["data_summary"],
        )
    else:
        request = ReportPlanRequest(
            report_type="hidden_hazard_survey",
            project_id=PROJECT_ID,
            user_request="生成脱敏项目 A 隐蔽致灾因素普查报告",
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
        )
    plan = service.plan(request)
    if plan["status"] != "planned" or plan["missingRequirements"]:
        raise RuntimeError(f"report plan has unresolved requirements: {plan}")
    return plan


def _poll_report(service: ReportAgentService, run_id: str, *, timeout: int = 180) -> dict[str, Any]:
    repository = PostgresReportRuntimeRepository(DATABASE_URL)
    deadline = time.monotonic() + timeout
    resume_count = 0
    while time.monotonic() < deadline:
        run = repository.get_run(run_id)
        if run is None:
            raise RuntimeError(f"report run disappeared: {run_id}")
        section_runs = repository.list_section_runs(run_id)
        if run.status in {"completed", "failed", "cancelled", "waiting_dependency", "waiting_user"}:
            return {
                "status": run.status,
                "resume_count": resume_count,
                "section_statuses": {item.section_key: item.status for item in section_runs},
            }
        active = {"ready", "generating"}
        has_active = any(item.status in active for item in section_runs)
        has_pending = any(item.status == "pending" for item in section_runs)
        if run.status != "planning" and has_pending and not has_active:
            service.resume(run_id)
            resume_count += 1
        time.sleep(1)
    raise TimeoutError(f"report run did not reach a terminal state: {run_id}")


def _docx_inspection(path: Path) -> dict[str, Any]:
    from docx import Document

    document = Document(path)
    return {
        "exists": path.is_file(),
        "size_bytes": path.stat().st_size,
        "paragraph_count": len(document.paragraphs),
        "table_count": len(document.tables),
        "figure_count": len(document.inline_shapes),
        "text_preview": "\n".join(item.text for item in document.paragraphs)[:1000],
    }


def _run_one(
    service: ReportAgentService,
    report_type: str,
    sources: dict[str, Any],
) -> dict[str, Any]:
    plan = _plan_report(service, report_type, sources)
    snapshot = _capture_source_snapshot(plan, sources)
    _persist_snapshot(DATABASE_URL, str(plan["reportVersionId"]), snapshot)
    if report_type == "slope_stability":
        packages = _slope_packages(plan, sources)
    elif report_type == "project_summary":
        packages = _project_summary_packages(plan, sources)
    else:
        packages = _hidden_hazard_packages(plan, sources)
    package_json = {key: value.model_dump(mode="json") for key, value in packages.items()}
    generated = service.generate(
        ReportGenerateRequest(
            plan_id=plan["planId"],
            report_id=plan["reportId"],
            project_id=PROJECT_ID,
            packages=package_json,
        )
    )
    run_id = str(generated["runId"])
    terminal = _poll_report(service, run_id)
    docx = service.export(run_id, "docx") if terminal["status"] == "completed" else None
    pdf_requested = os.environ.get("QCOPILOT_REPORT_E2E_PDF", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    pdf = (
        service.export(run_id, "pdf")
        if pdf_requested and docx and docx.get("status") == "success"
        else {"status": "not_requested", "reason": "DOCX-only acceptance requested"}
    )
    report_root = ARTIFACT_ROOT / "reports"
    docx_path = report_root / f"{run_id}.docx"
    pdf_path = report_root / f"{run_id}.pdf"
    detail = service.get_run_detail(run_id)
    result = {
        "report_type": report_type,
        "plan": plan,
        "source_snapshot": snapshot.model_dump(mode="json"),
        "run": generated,
        "terminal": terminal,
        "docx": docx,
        "pdf": pdf,
        "docx_inspection": _docx_inspection(docx_path) if docx_path.is_file() else None,
        "pdf_exists": pdf_path.is_file(),
        "detail": detail,
        "artifacts": [
            {
                "artifact_id": item.get("id"),
                "format": item.get("format"),
                "status": item.get("status"),
            }
            for item in detail.get("outputArtifacts", [])
        ],
    }
    output = EVIDENCE_ROOT / f"stage75-report-{report_type}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return result


async def run() -> dict[str, Any]:
    sources = await _resolve_sources()
    service = ReportAgentService(database_url=DATABASE_URL)
    selected = [
        item.strip()
        for item in os.environ.get(
            "QCOPILOT_REPORT_E2E_TYPES",
            "slope_stability,project_summary,hidden_hazard_survey",
        ).split(",")
        if item.strip()
    ]
    results = {item: _run_one(service, item, sources) for item in selected}
    return {
        "project_id": PROJECT_ID,
        "workflow_run_id": sources["workflow_snapshot"]["run"]["id"],
        "reports": results,
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run()), ensure_ascii=True, indent=2, default=str))
