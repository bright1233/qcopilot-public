"""Celery worker entry points for durable Report Agent execution."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import socket
from typing import Any

from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.platform.jobs.celery_app import celery_app
from app.reporting.claims import ClaimExtractor, NumericFactValidator
from app.reporting.events import PostgresReportEventRepository
from app.reporting.pdf_service import PDFConversionService
from app.reporting.planner import MissingRequirement, ReportSectionPlan
from app.reporting.registries import FactRegistry
from app.reporting.runtime import (
    PostgresReportRuntimeRepository,
    ReportRuntime,
)
from app.reporting.section_generator import (
    SectionEvidencePackage,
    SectionGenerationResult,
    SectionGenerator,
)
from app.reporting.section_validation import CrossSectionValidator, SectionReview, SectionValidator
from app.reporting.validators import ArtifactProvenanceValidator, CitationValidator


def _report_database_url(settings: Settings | None = None) -> str:
    runtime_settings = settings or get_settings()
    return runtime_settings.report_database_url or runtime_settings.stage4_database_url


def _report_runtime(settings: Settings | None = None) -> ReportRuntime:
    """Build the production runtime; PostgreSQL is deliberately fail-closed."""

    runtime_settings = settings or get_settings()
    database_url = _report_database_url(runtime_settings)
    return ReportRuntime(
        PostgresReportRuntimeRepository(database_url, settings=runtime_settings),
        PostgresReportEventRepository(database_url, settings=runtime_settings),
    )


@celery_app.task(name="qcopilot.report.health")
def report_health_task() -> dict[str, Any]:
    settings = get_settings()
    repository = PostgresReportRuntimeRepository(
        _report_database_url(settings), settings=settings
    )
    with repository.session_factory() as session:
        session.execute(text("select 1"))
    pdf_adapter = PDFConversionService(settings=settings).adapter
    return {
        "worker_name": socket.gethostname(),
        "queue": settings.celery_report_queue,
        "postgres": True,
        "docx": importlib.util.find_spec("docx") is not None,
        "pdf_optional": True,
        "pdf_enabled": settings.report_pdf_enabled,
        "pdf_ready": bool(getattr(pdf_adapter, "executable", None)),
        "pdf_adapter": getattr(pdf_adapter, "name", "unknown"),
        "pdf_reason": None
        if getattr(pdf_adapter, "executable", None)
        else "LibreOffice/soffice is not installed or not discoverable",
        "runtime": "report-postgres",
    }


@celery_app.task(name="qcopilot.report.pdf_health")
def report_pdf_health_task() -> dict[str, Any]:
    """Probe the isolated PDF queue without touching report state.

    DOCX generation remains available when this optional queue is down.  A
    separate probe makes the capability registry distinguish a live report
    worker from a live PDF renderer and prevents false-positive PDF routing.
    """

    adapter = PDFConversionService(settings=get_settings()).adapter
    executable = getattr(adapter, "executable", None)
    return {
        "pdf_optional": True,
        "pdf_ready": bool(executable),
        "pdf_adapter": getattr(adapter, "name", "unknown"),
        "pdf_reason": None
        if executable
        else "LibreOffice/soffice is not installed or not discoverable",
        "runtime": "report-pdf-render",
    }


@celery_app.task(
    bind=True,
    name="qcopilot.report.render_pdf",
    acks_late=True,
    track_started=True,
)
def render_report_pdf_task(
    task: Any,
    run_id: str,
    user_id: str | None = None,
    permissions: list[str] | None = None,
) -> dict[str, Any]:
    """Render a validated DOCX on the isolated LibreOffice worker.

    The API process intentionally does not need LibreOffice.  The task calls
    the same export service directly inside the ``report.render`` container,
    where the DOCX is reused and only the PDF conversion stage is executed.
    """

    from app.reporting.api_service import ReportAgentService

    settings = get_settings()
    service = ReportAgentService(database_url=_report_database_url(settings), settings=settings)
    return service.export(
        run_id,
        "pdf",
        user_id=user_id,
        permissions=tuple(permissions or ("admin",)),
        _render_on_worker=True,
    )


@celery_app.task(
    bind=True,
    name="qcopilot.report.generate",
    acks_late=True,
    track_started=True,
)
def generate_report_task(
    task: Any,
    run_id: str,
    packages_json: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate ready sections from caller-supplied, controlled evidence packages.

    The worker never invents source data.  A missing package is persisted as a
    waiting dependency and can be resumed after the resolver/workflow supplies it.
    """

    # Keep the task factory patchable for lightweight worker tests; the
    # default factory still resolves the current Settings instance.
    runtime = _report_runtime()
    repository = runtime.repository
    run = repository.get_run(run_id)
    if run is None:
        raise KeyError(f"report run not found: {run_id}")
    if run.status == "completed":
        return {"run_id": run_id, "status": "completed", "reused": True}
    if run.status in {"cancelled", "failed"}:
        return {"run_id": run_id, "status": run.status, "skipped": True}

    recovered = runtime.recover_after_restart(run_id)
    scheduled = list(dict.fromkeys([*recovered, *runtime.ready_sections(run_id)]))
    plan = repository.get_plan(run_id)
    plan_by_key = {section.section_key: section for section in plan.sections}
    persisted_packages = run.input_snapshot.get("packages", {})
    packages = {
        key: SectionEvidencePackage.model_validate(value)
        for key, value in (packages_json or persisted_packages or {}).items()
    }
    # A partial package submission is an intentional single-frontier
    # invocation (for example, a unit/API caller supplying only overview).
    # Do not mutate newly unlocked dependants into waiting_source in that
    # invocation.  Production Report Agent submissions carry the complete
    # controlled package map and therefore drain the DAG below.
    complete_package_map = set(packages).issuperset(plan_by_key)
    generated: list[str] = []
    waiting: list[str] = []
    failed: list[str] = []
    processed: set[str] = set()
    # A single Celery delivery drains the durable Section DAG in topological
    # frontiers. Independent sections run concurrently; a completed frontier
    # unlocks its dependants through the PostgreSQL-backed scheduler.
    while scheduled:
        frontier = list(dict.fromkeys(scheduled))
        scheduled.clear()
        runnable: list[tuple[str, ReportSectionPlan, SectionEvidencePackage]] = []
        for section_key in frontier:
            if section_key in processed:
                continue
            processed.add(section_key)
            section_plan = plan_by_key[section_key]
            package = packages.get(section_key)
            if package is None:
                runtime.mark_section_waiting(
                    run_id,
                    section_key,
                    status="waiting_source",
                    message=f"section evidence package is required: {section_key}",
                )
                waiting.append(section_key)
                continue
            package = _apply_package_requirements(section_plan, package)
            if package.missing_requirements:
                status = (
                    "waiting_user"
                    if any(
                        item.resolution == "waiting_user"
                        for item in package.missing_requirements
                    )
                    else "waiting_source"
                )
                message = "; ".join(item.message for item in package.missing_requirements)
                runtime.mark_section_waiting(
                    run_id,
                    section_key,
                    status=status,
                    message=message,
                )
                waiting.append(section_key)
                continue
            repository.update_section(
                run_id,
                section_key,
                status="generating",
                worker_task_id=getattr(task.request, "id", None),
            )
            runnable.append((section_key, section_plan, package))

        results = asyncio.run(
            _generate_section_frontier(
                runnable,
                run_id=run_id,
                report_id=run.report_id,
                report_version_id=str(run.input_snapshot.get("report_version_id") or run.id),
                project_id=run.project_id,
            )
        )
        for section_key, section_plan, package, result in results:
            if result.status == "generated" and result.content is not None:
                validation = _validate_section(
                    section_plan,
                    package,
                    result.content,
                    report_id=run.report_id,
                    report_version_id=str(
                        run.input_snapshot.get("report_version_id") or run.id
                    ),
                    project_id=run.project_id,
                )
                if not validation.valid:
                    message = "; ".join(issue.message for issue in validation.issues)
                    if validation.status in {"waiting_source", "waiting_user"}:
                        runtime.mark_section_waiting(
                            run_id,
                            section_key,
                            status=validation.status,
                            message=message,
                            output={
                                "content": result.content.model_dump(mode="json"),
                                "validation": validation.model_dump(mode="json"),
                                "quality_report": result.quality_report,
                            },
                        )
                        waiting.append(section_key)
                    else:
                        runtime.mark_section_failed(
                            run_id,
                            section_key,
                            error_code="section_validation_failed",
                            error_message=message,
                            output={"quality_report": result.quality_report},
                        )
                        failed.append(section_key)
                    continue
                runtime.mark_section_completed(
                    run_id,
                    section_key,
                    output={
                        "content": result.content.model_dump(mode="json"),
                        "source_refs": [ref.model_dump(mode="json") for ref in result.source_refs],
                        "validation": validation.model_dump(mode="json"),
                        "quality_report": result.quality_report,
                    },
                )
                generated.append(section_key)
            elif result.status in {"waiting_source", "waiting_user"}:
                runtime.mark_section_waiting(
                    run_id,
                    section_key,
                    status=result.status,
                    message=result.message,
                    output={
                        "content": result.content.model_dump(mode="json")
                        if result.content
                        else {},
                        "quality_report": result.quality_report,
                    },
                )
                waiting.append(section_key)
            else:
                runtime.mark_section_failed(
                    run_id,
                    section_key,
                    error_code=result.error_code or "section_generation_failed",
                    error_message=result.message,
                    output={"quality_report": result.quality_report},
                )
                failed.append(section_key)
        current = repository.get_run(run_id)
        if complete_package_map and current is not None and current.status == "generating":
            scheduled.extend(runtime.ready_sections(run_id))
    cross_section = _validate_cross_section(
        runtime,
        run_id,
        plan,
        packages,
        report_version_id=str(run.input_snapshot.get("report_version_id") or run.id),
    )
    if cross_section.status == "source_conflict":
        message = "; ".join(issue.message for issue in cross_section.issues)
        runtime.mark_source_conflict(run_id, message)
        waiting.append("cross_section")
    current = repository.get_run(run_id)
    return {
        "run_id": run_id,
        "status": current.status if current else "unknown",
        "generated_sections": generated,
        "waiting_sections": waiting,
        "failed_sections": failed,
        "cross_section_status": cross_section.status,
        "worker_task_id": getattr(task.request, "id", None),
    }


async def _generate_section_frontier(
    sections: list[tuple[str, ReportSectionPlan, SectionEvidencePackage]],
    *,
    run_id: str,
    report_id: str,
    report_version_id: str,
    project_id: str,
) -> list[tuple[str, ReportSectionPlan, SectionEvidencePackage, Any]]:
    settings = get_settings()
    semaphore = asyncio.Semaphore(settings.report_section_concurrency)

    async def generate_one(
        item: tuple[str, ReportSectionPlan, SectionEvidencePackage],
    ) -> tuple[str, ReportSectionPlan, SectionEvidencePackage, Any]:
        section_key, plan, package = item
        async with semaphore:
            result = await _generate_section(
                plan,
                package,
                run_id=run_id,
                report_id=report_id,
                report_version_id=report_version_id,
                project_id=project_id,
            )
        return section_key, plan, package, result

    return list(await asyncio.gather(*(generate_one(item) for item in sections)))


async def _generate_section(
    plan: ReportSectionPlan,
    package: SectionEvidencePackage,
    *,
    run_id: str | None = None,
    report_id: str | None = None,
    report_version_id: str | None = None,
    project_id: str | None = None,
):
    if _report_agent_team_enabled(
        project_id=project_id,
        report_id=report_id,
    ):
        if not all((run_id, report_id, report_version_id, project_id)):
            return SectionGenerationResult(
                status="failed",
                message=(
                    "report Agent Team requires durable run, report, version, and project scope"
                ),
            )
        from app.reporting.agent_team import ReportSectionAgentTeam

        def validate_section(
            current_plan: ReportSectionPlan,
            evidence: SectionEvidencePackage,
            content: Any,
        ):
            return _validate_section(
                current_plan,
                evidence,
                content,
                report_id=str(report_id),
                report_version_id=str(report_version_id),
                project_id=str(project_id),
            )

        return await ReportSectionAgentTeam(validator=validate_section).generate(
            plan,
            package,
            run_id=str(run_id),
            project_id=str(project_id),
        )
    return await SectionGenerator().generate(plan, package)


def _report_agent_team_enabled(*, project_id: str | None, report_id: str | None) -> bool:
    settings = get_settings()
    if not settings.report_agent_team_enabled:
        return False
    percentage = settings.report_agent_team_rollout_percentage
    if percentage <= 0:
        return False
    if percentage >= 100:
        return True
    cohort_key = f"{project_id or ''}|{report_id or ''}"
    bucket = int(hashlib.sha256(cohort_key.encode("utf-8")).hexdigest()[:8], 16) % 100
    return bucket < percentage


def _validate_section(
    plan: ReportSectionPlan,
    package: SectionEvidencePackage,
    content: Any,
    *,
    report_id: str,
    report_version_id: str,
    project_id: str,
):
    extracted = ClaimExtractor().extract(
        content,
        report_version_id=report_version_id,
        section_id=plan.section_key,
    )
    facts = FactRegistry()
    facts.register_many(package.project_facts)
    numeric = NumericFactValidator().validate(extracted.claims, facts)
    evidence = package.citations or package.rag_evidence
    citation = CitationValidator().validate(
        evidence,
        report_id=report_id,
        report_version_id=report_version_id,
        section_id=plan.section_key,
        claims=extracted.claims,
    )
    artifact = ArtifactProvenanceValidator().validate(
        [*package.workflow_artifacts, *package.figures], project_id=project_id
    )
    return SectionValidator().validate(
        plan,
        package,
        content,
        numeric_validation=numeric,
        citation_validation=citation,
        artifact_validation=artifact,
    )


def _validate_cross_section(
    runtime: ReportRuntime,
    run_id: str,
    plan: Any,
    packages: dict[str, SectionEvidencePackage],
    *,
    report_version_id: str,
):
    facts = FactRegistry()
    reviews: list[SectionReview] = []
    extractor = ClaimExtractor()
    known_figures: set[str] = set()
    known_tables: set[str] = set()
    for package in packages.values():
        facts.register_many(package.project_facts)
        known_figures.update(
            artifact.artifact_id
            for artifact in [*package.figures, *package.workflow_artifacts]
        )
        known_tables.update(
            str(item.get("table_key") or item.get("id") or "")
            for item in package.tables
        )
    for section_run in runtime.repository.list_section_runs(run_id):
        if section_run.status != "completed":
            continue
        raw_content = (section_run.output or {}).get("content")
        if not raw_content:
            continue
        package = packages.get(section_run.section_key)
        if package is None:
            continue
        from app.reporting.section_generator import ReportContentIR

        parsed_content = ReportContentIR.model_validate(raw_content)
        claims = extractor.extract(
            parsed_content,
            report_version_id=report_version_id,
            section_id=section_run.section_key,
        ).claims
        reviews.append(
            SectionReview(
                section_key=section_run.section_key,
                content=parsed_content,
                claims=claims,
                facts=package.project_facts,
            )
        )
    return CrossSectionValidator().validate(
        reviews,
        facts,
        known_figure_keys=known_figures,
        known_table_keys=known_tables,
    )


def _apply_package_requirements(
    plan: ReportSectionPlan, package: SectionEvidencePackage
) -> SectionEvidencePackage:
    source_types = {ref.source_type for ref in package.source_refs}
    missing = list(package.missing_requirements)
    source_requirements = {
        "project_metadata": ("missing_project_field", "waiting_user"),
        "data_query": ("missing_query_data", "run_data_query"),
        "rag_evidence": ("missing_document_evidence", "run_rag_search"),
        "workflow_artifact": ("missing_workflow_artifact", "run_workflow"),
    }
    for source_type in plan.required_sources:
        if source_type not in source_types:
            requirement_type, resolution = source_requirements[source_type]
            missing.append(
                MissingRequirement(
                    requirement_type=requirement_type,
                    requirement_id=f"{plan.section_key}:{source_type}",
                    section_key=plan.section_key,
                    message=f"{plan.title} requires a verified {source_type} source",
                    resolution=resolution,
                )
            )
    artifact_keys = {
        artifact.artifact_id
        for artifact in [*package.workflow_artifacts, *package.figures]
    } | {
        str(artifact.metadata.get("figure_key"))
        for artifact in package.figures
        if artifact.metadata.get("figure_key")
    }
    for artifact_key in plan.required_artifacts:
        if artifact_key not in artifact_keys:
            missing.append(
                MissingRequirement(
                    requirement_type="missing_figure",
                    requirement_id=f"{plan.section_key}:{artifact_key}",
                    section_key=plan.section_key,
                    message=f"required workflow figure is missing: {artifact_key}",
                    resolution="run_workflow",
                )
            )
    table_keys = {str(item.get("table_key") or item.get("id") or "") for item in package.tables}
    for table_key in plan.required_tables:
        if table_key not in table_keys:
            missing.append(
                MissingRequirement(
                    requirement_type="missing_table",
                    requirement_id=f"{plan.section_key}:{table_key}",
                    section_key=plan.section_key,
                    message=f"required table is missing: {table_key}",
                    resolution="run_data_query",
                )
            )
    return package.model_copy(update={"missing_requirements": missing})
