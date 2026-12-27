"""Run the real Zhaoyuan gold-targeting report closure.

The script composes only values returned by the existing project, data.query,
rag.search and Workflow Artifact resolvers.  The report worker remains the
single owner of section generation and DOCX rendering.
"""

# ruff: noqa: E402, E501

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

os.environ.setdefault("QCOPILOT_RUNTIME_PROFILE", "production")
os.environ.setdefault("QCOPILOT_REPOSITORY", "postgres")
os.environ.setdefault("QCOPILOT_WORKFLOW_PERSISTENCE", "postgres")
os.environ.setdefault("QCOPILOT_WORKFLOW_EXECUTOR", "celery")
os.environ.setdefault("QCOPILOT_ARTIFACT_ROOT", str(Path(__file__).resolve().parents[2] / "data" / "sichuan_hongya_geohazard_closure" / "managed_assets" / "workflow_artifacts"))
os.environ.setdefault("QCOPILOT_DATA_ASSET_ROOT", str(Path(__file__).resolve().parents[2] / "data" / "sichuan_hongya_geohazard_closure" / "managed_assets"))
os.environ.setdefault("QCOPILOT_REPORT_PDF_ENABLED", "false")

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import ReportVersion
from app.db.session import build_engine
from app.reporting.api_service import ReportAgentService
from app.reporting.composers import MapFigureComposer, MapFigureRequest
from app.reporting.domain import ReportFact, ReportTable, SourceRef
from app.reporting.registries import (
    ArtifactRegistry,
    EvidenceRecord,
    EvidenceRegistry,
    RegisteredArtifact,
    SourceSnapshot,
)
from app.reporting.resolvers import (
    DataResolver,
    ProjectContextResolver,
    RAGEvidenceResolver,
    WorkflowArtifactResolver,
)
from app.reporting.runtime import PostgresReportRuntimeRepository
from app.reporting.section_generator import SectionEvidencePackage
from app.schemas.reporting import ReportGenerateRequest, ReportPlanRequest
from app.workflow.artifacts import ArtifactStore
from app.workflow.persistence import WorkflowPersistence

PROJECT_ID = "project_zhaoyuan_gold_targeting"
USER_ID = "user_admin"
KNOWLEDGE_BASE_ID = "kb_zhaoyuan_gold_targeting"
WORKFLOW_RUN_ID = "workflow_run_a6bedafbf7d34816"
WORKFLOW_ARTIFACT_ID = "artifact_d621aefe0f7f43c5b08336cb61301667"


def _ref(value: SourceRef | None) -> SourceRef:
    if value is None:
        raise RuntimeError("resolver returned no SourceRef")
    return value


def _evidence_records(
    citations: list[dict[str, Any]], evidences: list[dict[str, Any]]
) -> list[EvidenceRecord]:
    registry = EvidenceRegistry()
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
            raise RuntimeError(f"citation has no matching evidence: {citation}")
        citation_id = str(citation.get("citation_id") or "").strip()
        document_id = str(citation.get("document_id") or "").strip()
        if not citation_id or not document_id:
            raise RuntimeError("citation is missing stable IDs")
        source_ref = SourceRef(
            source_type="rag_evidence",
            source_id=citation_id,
            locator=f"{document_id}#p{citation.get('page_start') or 'unknown'}",
            permission_context=f"project:{PROJECT_ID}",
            metadata={
                "document_id": document_id,
                "document_title": citation.get("document_title"),
                "chunk_id": citation.get("chunk_id"),
                "page_start": citation.get("page_start"),
                "page_end": citation.get("page_end"),
            },
        )
        outcome = registry.register(citation, match, source_ref)
        if outcome.status not in {"registered", "duplicate"}:
            raise RuntimeError(f"evidence registry rejected citation: {outcome}")
    return registry.all()


def _citation_excerpt(record: EvidenceRecord) -> EvidenceRecord:
    """Keep an exact, non-numeric excerpt for a citation-only report note.

    The complete public commodity chunk contains numeric tables. Numeric
    claims must be represented by ReportFact, so this report carries a
    short exact text excerpt as the document citation and leaves numerical
    interpretation to the separately registered data.query facts.
    """
    content = str(record.evidence.get("content") or "")
    normalized = re.sub(r"\s+", " ", content).strip()
    compact = re.sub(r"\s+", "", content)
    candidates = [part.strip() for part in re.split(r"(?<=[.!?。！？])", normalized)]
    compact_candidates = [part for part in re.split(r"(?<=[.!?。！？])", compact) if part]
    preferred_terms = (
        "金矿化的空间分布严格受断裂构造的控制",
        "下盘绢英岩化岩石为金矿化最有利的部位",
        "断层泥以下的绢英岩化蚀变带是Au元素出现异常的主要部位",
    )
    excerpt = next(
        (
            part
            for part in compact_candidates
            if any(term in part for term in preferred_terms)
            and not re.search(r"\d", part)
        ),
        None,
    )
    excerpt = excerpt or next(
        (
            part
            for part in candidates
            if len(part) >= 40
            and not re.search(r"\d", part)
            and re.search(r"[\u4e00-\u9fff]", part)
        ),
        None,
    )
    if excerpt is None:
        raise RuntimeError(
            f"citation {record.citation_id} has no non-numeric exact excerpt; "
            "numeric evidence must be registered as a ReportFact first"
        )
    return record.model_copy(
        update={"evidence": {**record.evidence, "content": excerpt}}
    )


def _select_ore_control_evidence(records: list[EvidenceRecord]) -> EvidenceRecord:
    if not records:
        raise RuntimeError("rag.search returned no evidence for ore-control analysis")

    def score(record: EvidenceRecord) -> tuple[int, int, int]:
        content = str(record.evidence.get("content") or "").lower()
        page = record.page_start or 0
        heading = " ".join(record.evidence.get("heading_path") or []).lower()
        return (
            content.count("断裂") * 12
            + content.count("成矿") * 12
            + content.count("控矿") * 12
            + content.count("蚀变") * 8
            + (35 if "4.1" in heading or "4.2" in heading else 0)
            + (20 if 4 <= page <= 8 else 0),
            -abs(page - 7) if page else -999,
            -len(content),
        )

    return max(records, key=score)


def _fact(
    version_id: str,
    section_id: str,
    key: str,
    value: Any,
    source_type: str,
    source_ref: SourceRef,
    unit: str | None = None,
) -> ReportFact:
    value_type = "number" if isinstance(value, (int, float)) and not isinstance(value, bool) else "text"
    return ReportFact(
        report_version_id=version_id,
        section_id=section_id,
        fact_key=key,
        value=value,
        unit=unit,
        value_type=value_type,
        source_type=source_type,  # type: ignore[arg-type]
        source_ref=source_ref,
    )


def _count_fact(
    version_id: str,
    result: Any,
    source_ref: SourceRef,
    *,
    section_id: str,
    fact_key: str,
    unit: str = "个",
) -> ReportFact:
    rows = result.result.get("rows", [])
    if not rows or "count" not in rows[0]:
        raise RuntimeError(f"aggregate result has no count row: {result.result}")
    return _fact(version_id, section_id, fact_key, rows[0]["count"], "data_query", source_ref, unit)


def _table(
    version_id: str,
    values: list[tuple[str, Any, str, SourceRef]],
) -> ReportTable:
    source_refs: list[SourceRef] = []
    for *_rest, source_ref in values:
        if not any(
            item.source_type == source_ref.source_type
            and item.source_id == source_ref.source_id
            and item.source_version == source_ref.source_version
            for item in source_refs
        ):
            source_refs.append(source_ref)
    return ReportTable(
        report_version_id=version_id,
        table_key="data_summary",
        title="招远市金矿点与断层空间关系统计",
        columns=[{"name": "指标"}, {"name": "数值"}, {"name": "单位"}],
        rows=[
            {"指标": label, "数值": value, "单位": unit}
            for label, value, unit, _source_ref in values
        ],
        source_refs=source_refs,
        section_key="conclusion",
    )


def _package(
    section_key: str,
    *,
    facts: list[ReportFact] = (),
    results: list[Any] = (),
    records: list[EvidenceRecord] = (),
    artifacts: list[RegisteredArtifact] = (),
    figures: list[RegisteredArtifact] = (),
    tables: list[ReportTable] = (),
    extra_refs: list[SourceRef] = (),
) -> SectionEvidencePackage:
    query_refs = [_ref(item.source_ref) for item in results]
    table_refs = [source_ref for table in tables for source_ref in table.source_refs]
    source_refs = [
        *extra_refs,
        *(item.source_ref for item in facts),
        *query_refs,
        *(item.source_ref for item in records),
        *(item.source_ref for item in artifacts),
        *(item.source_ref for item in figures),
        *table_refs,
    ]
    return SectionEvidencePackage(
        section_key=section_key,
        project_facts=list(facts),
        query_results=[item.result for item in results],
        query_source_refs=query_refs,
        rag_evidence=list(records),
        citations=list(records),
        workflow_artifacts=list(artifacts),
        figures=list(figures),
        tables=[item.model_dump(mode="json") for item in tables],
        table_source_refs=table_refs,
        source_refs=source_refs,
    )


async def _run() -> dict[str, Any]:
    database_url = settings.database_url
    permissions = ("admin", f"project:{PROJECT_ID}", f"knowledge_base:{KNOWLEDGE_BASE_ID}")
    persistence = WorkflowPersistence(database_url)
    context_resolution = ProjectContextResolver(
        database_url=database_url,
        workflow_persistence=persistence,
    ).resolve(PROJECT_ID, user_id=USER_ID, permissions=permissions)
    if context_resolution.status != "resolved" or context_resolution.context is None:
        raise RuntimeError(f"project context did not resolve: {context_resolution}")
    context = context_resolution.context
    project_ref = _ref(context.source_refs[0] if context.source_refs else None)

    data_resolution = await DataResolver().resolve(
        "统计招远市金矿点数量",
        project_id=PROJECT_ID,
        user_id=USER_ID,
        task_id="zhaoyuan-report-data",
        permissions=permissions,
    )
    if data_resolution.status != "resolved" or data_resolution.result is None or data_resolution.source_ref is None:
        raise RuntimeError(f"data.query did not resolve: {data_resolution}")
    data_ref = _ref(data_resolution.source_ref)

    fault_resolution = await DataResolver().resolve(
        "统计招远市断层数量",
        project_id=PROJECT_ID,
        user_id=USER_ID,
        task_id="zhaoyuan-report-faults",
        permissions=permissions,
    )
    if fault_resolution.status != "resolved" or fault_resolution.result is None or fault_resolution.source_ref is None:
        raise RuntimeError(f"fault data.query did not resolve: {fault_resolution}")
    fault_ref = _ref(fault_resolution.source_ref)

    spatial_resolution = await DataResolver().resolve(
        "查询断层5公里内的矿点",
        project_id=PROJECT_ID,
        user_id=USER_ID,
        task_id="zhaoyuan-report-fault-spatial",
        permissions=permissions,
    )
    if spatial_resolution.status != "resolved" or spatial_resolution.result is None or spatial_resolution.source_ref is None:
        raise RuntimeError(f"fault spatial data.query did not resolve: {spatial_resolution}")
    spatial_ref = _ref(spatial_resolution.source_ref)

    rag_resolution = await RAGEvidenceResolver().resolve(
        "招平断裂 构造 控矿 蚀变 金矿",
        project_id=PROJECT_ID,
        user_id=USER_ID,
        task_id="zhaoyuan-report-ore-control",
        permissions=permissions,
        knowledge_base_ids=(KNOWLEDGE_BASE_ID,),
    )
    if rag_resolution.status != "resolved":
        raise RuntimeError(f"rag.search did not resolve: {rag_resolution}")
    evidence = _evidence_records(rag_resolution.citations, rag_resolution.evidences)

    workflow_resolver = WorkflowArtifactResolver(
        database_url=database_url,
        persistence=persistence,
        artifact_store=ArtifactStore(Path(os.environ["QCOPILOT_ARTIFACT_ROOT"])),
    )
    resolved = workflow_resolver.resolve(WORKFLOW_ARTIFACT_ID, project_id=PROJECT_ID, expected_type="vector")
    if resolved.status != "resolved" or resolved.source_ref is None or resolved.artifact is None:
        raise RuntimeError(f"Workflow Artifact did not resolve: {resolved}")
    artifact_registry = ArtifactRegistry()
    registration = artifact_registry.register(resolved.artifact, resolved.source_ref, managed_path=resolved.managed_path)
    if registration.status not in {"registered", "duplicate"}:
        raise RuntimeError(f"artifact registry rejected Workflow Artifact: {registration}")
    workflow_artifact = artifact_registry.get(WORKFLOW_ARTIFACT_ID)
    if workflow_artifact is None:
        raise RuntimeError("Workflow Artifact registry returned no artifact")

    service = ReportAgentService(database_url=database_url)
    plan = service.plan(
        ReportPlanRequest(
            report_type="project_summary",
            project_id=PROJECT_ID,
            user_request="生成山东省招远市金矿找矿靶区初步评价报告",
            template_id="system_project_summary",
            template_version=1,
            available_sources=["project_metadata", "data_query", "rag_evidence", "workflow_artifact"],
            available_artifacts=["analysis_map"],
            available_tables=["data_summary"],
        ),
        user_id=USER_ID,
        permissions=permissions,
    )
    if plan.get("status") != "planned" or plan.get("missingRequirements"):
        raise RuntimeError(f"report plan has unresolved requirements: {plan}")
    version_id = str(plan["reportVersionId"])
    source_snapshot = SourceSnapshot.capture(
        snapshot_id=f"snapshot_zhaoyuan_{version_id}",
        project_id=PROJECT_ID,
        template_ref=SourceRef(
            source_type="template_version",
            source_id="system_project_summary:v1",
            source_version="1",
            permission_context=f"project:{PROJECT_ID}",
        ),
        project_metadata_ref=project_ref,
        knowledge_base_refs=[SourceRef(source_type="knowledge_base", source_id=KNOWLEDGE_BASE_ID, permission_context=f"project:{PROJECT_ID}")],
        data_query_refs=[data_ref, fault_ref, spatial_ref],
        workflow_artifact_refs=[workflow_artifact.source_ref],
    )
    with Session(build_engine(database_url)) as session:
        version = session.get(ReportVersion, version_id)
        if version is None:
            raise RuntimeError(f"report version not found: {version_id}")
        version.source_snapshot_json = source_snapshot.model_dump(mode="json")
        session.commit()

    map_result = MapFigureComposer(ArtifactStore(Path(os.environ["QCOPILOT_ARTIFACT_ROOT"]))).compose(
        MapFigureRequest(
            figure_key="analysis_map",
            title="招远金矿点 5 公里影响范围（Workflow Artifact）",
            project_id=PROJECT_ID,
            report_run_id=f"plan_{version_id}",
            source_artifact=workflow_artifact,
            show_north_arrow=True,
        )
    )
    if map_result.status != "resolved" or map_result.artifact is None:
        raise RuntimeError(f"map composition did not resolve: {map_result}")
    map_figure = map_result.artifact

    project_fact = _fact(version_id, "overview", "project_name", context.name, "project_metadata", project_ref)
    count_fact = _count_fact(
        version_id,
        data_resolution,
        data_ref,
        section_id="data_summary",
        fact_key="gold_deposit_count",
    )
    fault_count_fact = _count_fact(
        version_id,
        fault_resolution,
        fault_ref,
        section_id="analysis",
        fact_key="active_fault_count",
    )
    spatial_count_fact = _fact(
        version_id,
        "analysis",
        "active_fault_within_5km_count",
        spatial_resolution.result.get("total_returned", 0),
        "data_query",
        spatial_ref,
        "个",
    )
    table = _table(
        version_id,
        [
            ("金矿点数量", count_fact.value, "个", data_ref),
            ("招远市活动断层数量", fault_count_fact.value, "条", fault_ref),
            ("金矿点5公里内断层数量", spatial_count_fact.value, "条", spatial_ref),
        ],
    )
    citation_excerpt = _citation_excerpt(_select_ore_control_evidence(evidence)) if evidence else None
    packages = {
        "overview": _package("overview", facts=[project_fact], extra_refs=[project_ref]),
        "data_summary": _package(
            "data_summary",
            facts=[count_fact],
            results=[data_resolution],
            extra_refs=[project_ref],
        ),
        "analysis": _package(
            "analysis",
            facts=[fault_count_fact, spatial_count_fact],
            artifacts=[workflow_artifact],
            figures=[map_figure],
            records=[citation_excerpt] if citation_excerpt else [],
            results=[spatial_resolution],
            extra_refs=[project_ref],
        ),
        "conclusion": _package(
            "conclusion",
            facts=[count_fact, fault_count_fact, spatial_count_fact],
            results=[data_resolution, fault_resolution, spatial_resolution],
            tables=[table],
            extra_refs=[project_ref],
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
        permissions=permissions,
    )
    run_id = str(generated["runId"])
    repository = PostgresReportRuntimeRepository(database_url)
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        run = repository.get_run(run_id)
        if run is None:
            raise RuntimeError(f"report run disappeared: {run_id}")
        if run.status in {"completed", "failed", "cancelled", "waiting_user", "waiting_dependency"}:
            break
        await asyncio.sleep(1)
    run = repository.get_run(run_id)
    if run is None or run.status != "completed":
        raise RuntimeError(f"report did not complete: {run}")
    exported = service.export(run_id, "docx", user_id=USER_ID, permissions=permissions)
    detail = service.get_run_detail(run_id)
    return {
        "project_id": PROJECT_ID,
        "report_id": plan["reportId"],
        "plan_id": plan["planId"],
        "run_id": run_id,
        "workflow_run_id": WORKFLOW_RUN_ID,
        "workflow_artifact_id": WORKFLOW_ARTIFACT_ID,
        "data_query_result_id": data_ref.source_id,
        "rag_citation_ids": [citation_excerpt.citation_id] if citation_excerpt else [],
        "status": run.status,
        "docx": exported,
        "detail": detail,
    }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(_run()), ensure_ascii=False, indent=2))
