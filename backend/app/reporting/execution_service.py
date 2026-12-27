"""Report query, planning and lifecycle operations for the report facade."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.db.models import Report as ReportRow
from app.db.models import ReportArtifact as ReportArtifactRow
from app.db.models import ReportRun as ReportRunRow
from app.db.models import ReportSection as ReportSectionRow
from app.db.models import ReportSectionRun as ReportSectionRunRow
from app.db.models import ReportVersion as ReportVersionRow
from app.reporting.events import PostgresReportEventRepository
from app.reporting.planner import ReportPlan
from app.reporting.resolvers import ProjectContextResolver
from app.reporting.runtime import (
    PostgresReportRuntimeRepository,
    ReportRunRequest,
    ReportRuntime,
)
from app.schemas.reporting import (
    ReportGenerateRequest,
    ReportPlanRequest,
)

from .errors import ReportAgentError


class ReportExecutionMixin:
    def list_reports(
        self, page: int = 1, page_size: int = 20, project_id: str | None = None
    ) -> dict[str, Any]:
        with self.session_factory() as session:
            statement = select(ReportRow).order_by(ReportRow.created_at.desc())
            if project_id:
                statement = statement.where(ReportRow.project_id == project_id)
            rows = session.scalars(statement).all()
            start = (page - 1) * page_size
            values: list[dict[str, Any]] = []
            for row in rows[start : start + page_size]:
                run = session.scalar(
                    select(ReportRunRow)
                    .where(ReportRunRow.report_id == row.id)
                    .order_by(ReportRunRow.created_at.desc())
                    .limit(1)
                )
                artifacts = (
                    session.scalars(
                        select(ReportArtifactRow)
                        .where(ReportArtifactRow.report_run_id == run.id)
                        .order_by(ReportArtifactRow.created_at.desc())
                    ).all()
                    if run
                    else []
                )
                values.append(
                    {
                        # ``id`` remains the report id for the list contract.  A
                        # run must be addressed explicitly by ``run_id``.
                        "id": row.id,
                        "report_id": row.id,
                        "run_id": run.id if run else None,
                        "artifact_id": artifacts[0].artifact_id if artifacts else None,
                        "artifact_refs": [
                            {
                                "artifact_id": item.artifact_id,
                                "artifact_type": item.artifact_type,
                                "format": item.format,
                                "status": item.status,
                            }
                            for item in artifacts
                        ],
                        "name": row.title or row.name,
                        "template": row.template_id or "",
                        "status": self._status_label(row.status),
                        "progress": row.progress,
                        "created_at": row.created_at.isoformat(),
                        "project": row.project_id,
                    }
                )
        return {
            "items": values,
            "total": len(rows),
            "page": page,
            "page_size": page_size,
        }

    def list_exports(
        self,
        page: int = 1,
        page_size: int = 20,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """List only persisted report artifacts; never synthesize export rows."""
        with self.session_factory() as session:
            statement = (
                select(ReportArtifactRow, ReportRunRow, ReportRow)
                .join(ReportRunRow, ReportRunRow.id == ReportArtifactRow.report_run_id)
                .join(ReportRow, ReportRow.id == ReportRunRow.report_id)
                .order_by(ReportArtifactRow.created_at.desc())
            )
            if project_id:
                statement = statement.where(ReportRunRow.project_id == project_id)
            records = session.execute(statement).all()

        values: list[dict[str, Any]] = []
        for artifact, run, report in records:
            size_bytes: int | None = None
            storage_uri = artifact.storage_uri or ""
            if storage_uri and "://" not in storage_uri:
                path = Path(storage_uri)
                if path.is_file():
                    size_bytes = path.stat().st_size
            values.append(
                {
                    "id": artifact.id,
                    "artifact_id": artifact.artifact_id,
                    "artifact_type": artifact.artifact_type,
                    "format": artifact.format,
                    "name": report.title or report.name,
                    "report_id": report.id,
                    "run_id": run.id,
                    "project_id": run.project_id,
                    "status": artifact.status,
                    "size_bytes": size_bytes,
                    "created_at": artifact.created_at.isoformat(),
                }
            )
        start = (page - 1) * page_size
        return {
            "items": values[start : start + page_size],
            "total": len(values),
            "page": page,
            "page_size": page_size,
        }

    def get_report(self, report_id: str) -> dict[str, Any]:
        with self.session_factory() as session:
            row = session.get(ReportRow, report_id)
            if row is None:
                raise ReportAgentError("report not found", code="report_not_found")
            latest_run = session.scalar(
                select(ReportRunRow)
                .where(ReportRunRow.report_id == row.id)
                .order_by(ReportRunRow.created_at.desc())
                .limit(1)
            )
            artifacts = (
                session.scalars(
                    select(ReportArtifactRow)
                    .where(ReportArtifactRow.report_run_id == latest_run.id)
                    .order_by(ReportArtifactRow.created_at.desc())
                ).all()
                if latest_run
                else []
            )
            return {
                "id": row.id,
                "report_id": row.id,
                "run_id": latest_run.id if latest_run else None,
                "artifact_id": artifacts[0].artifact_id if artifacts else None,
                "artifact_refs": [
                    {
                        "artifact_id": item.artifact_id,
                        "artifact_type": item.artifact_type,
                        "format": item.format,
                        "status": item.status,
                    }
                    for item in artifacts
                ],
                "name": row.title or row.name,
                "template": row.template_id or "",
                "status": self._status_label(row.status),
                "progress": row.progress,
                "created_at": row.created_at.isoformat(),
                "project": row.project_id,
            }

    def plan(
        self,
        request: ReportPlanRequest,
        *,
        user_id: str | None = None,
        permissions: Sequence[str] = ("admin",),
    ) -> dict[str, Any]:
        try:
            report_type = self.report_types.get(request.report_type)
        except KeyError as exc:
            raise ReportAgentError(str(exc), code="unknown_report_type") from exc
        candidates = self._catalog(request.report_type)
        resolution = self.template_resolver.resolve(
            report_type=request.report_type,
            candidates=candidates,
            project_id=request.project_id,
            explicit_template_id=request.template_id,
            explicit_template_version=request.template_version,
        )
        if resolution.status != "resolved" or resolution.selected is None:
            raise ReportAgentError(
                resolution.reason or "a report template must be selected",
                status="waiting_user" if resolution.status == "waiting_user" else "missing",
                code="template_selection_required",
            )
        context = ProjectContextResolver(database_url=self.database_url).resolve(
            request.project_id,
            user_id=user_id,
            permissions=permissions,
        )
        if context.status == "forbidden":
            raise ReportAgentError(
                context.message or "project permission denied",
                status="failed",
                code="project_forbidden",
            )
        if context.status == "failed":
            raise ReportAgentError(
                context.message or "project source is unavailable",
                status="failed",
                code="project_source_failed",
            )
        # A caller may report which upstream resolvers are available, but it
        # may not self-attest project metadata.  That source is accepted only
        # after the real PostgreSQL project resolver has returned a row.
        available_sources = set(request.available_sources) - {"project_metadata"}
        if context.status == "resolved":
            available_sources.add("project_metadata")
        try:
            plan = self.planner.plan(
                user_request=request.user_request,
                report_type=report_type,
                template=resolution.selected.definition,
                project_name=context.context.name if context.context else None,
                available_source_categories=available_sources,
                available_artifacts=set(request.available_artifacts),
                available_tables=set(request.available_tables),
            )
        except ValueError as exc:
            raise ReportAgentError(
                str(exc),
                status="waiting_user",
                code="template_semantic_mapping_required",
            ) from exc
        report_id = f"report_{uuid4().hex[:16]}"
        version_id = f"report_version_{uuid4().hex[:16]}"
        now = datetime.now(UTC)
        with self.session_factory() as session:
            session.add(
                ReportRow(
                    id=report_id,
                    name=plan.title,
                    project_id=request.project_id,
                    report_type=request.report_type,
                    template_id=plan.template_id,
                    template_version=plan.template_version,
                    title=plan.title,
                    status="draft",
                    progress=0,
                    current_version=1,
                    created_by="report-agent",
                    created_at=now,
                    updated_at=now,
                )
            )
            session.add(
                ReportVersionRow(
                    id=version_id,
                    report_id=report_id,
                    version=1,
                    template_version=plan.template_version,
                    plan_json=plan.model_dump(mode="json"),
                    content_snapshot_json={},
                    source_snapshot_json={
                        "project_context_status": context.status,
                        "available_sources": sorted(available_sources),
                    },
                    provenance_json={"planner": "stage7.report_planner"},
                    created_at=now,
                    created_by="report-agent",
                    status="draft",
                )
            )
            session.commit()
        return {
            "status": "planned" if not plan.missing_requirements else "waiting_dependency",
            "planId": version_id,
            "reportId": report_id,
            "reportVersionId": version_id,
            **plan.model_dump(mode="json"),
            "missingRequirements": [
                item.model_dump(mode="json") for item in plan.missing_requirements
            ],
        }

    def generate(
        self,
        request: ReportGenerateRequest,
        *,
        user_id: str | None = None,
        permissions: Sequence[str] = ("admin",),
    ) -> dict[str, Any]:
        with self.session_factory() as session:
            version = session.get(ReportVersionRow, request.plan_id)
            if version is None:
                raise ReportAgentError("report plan not found", code="plan_not_found")
            if version.report_id != request.report_id and request.report_id is not None:
                raise ReportAgentError(
                    "report plan does not belong to report", code="plan_mismatch"
                )
            plan = ReportPlan.model_validate(version.plan_json)
            report_id = version.report_id
            report = session.get(ReportRow, report_id)
            if report is None:
                raise ReportAgentError("report record not found", code="report_not_found")
            if report.project_id != request.project_id:
                raise ReportAgentError(
                    "report project does not match the requested project",
                    code="project_forbidden",
                )
        context = ProjectContextResolver(database_url=self.database_url).resolve(
            request.project_id,
            user_id=user_id,
            permissions=permissions,
        )
        if context.status != "resolved":
            raise ReportAgentError(
                context.message or "project permission denied",
                code="project_forbidden",
            )
        runtime = ReportRuntime(
            PostgresReportRuntimeRepository(self.database_url),
            PostgresReportEventRepository(self.database_url),
        )
        run = runtime.create_run(
            ReportRunRequest(
                **plan.model_dump(),
                report_id=report_id,
                report_version=version.version,
                report_version_id=version.id,
                project_id=request.project_id,
                created_by="report-agent",
                packages=request.packages,
            )
        )
        task_id = self._enqueue(run.id, request.packages)
        PostgresReportRuntimeRepository(self.database_url).update_run(
            run.id, task_id=task_id, worker_task_id=task_id
        )
        return {"runId": run.id, "status": run.status, "taskId": task_id}

    def resume(self, run_id: str) -> dict[str, Any]:
        runtime = self._runtime()
        existing = runtime.repository.get_run(run_id)
        if existing is None:
            raise ReportAgentError("report run not found", code="run_not_found")
        section_runs = runtime.repository.list_section_runs(run_id)
        has_inflight_section = any(item.status in {"ready", "generating"} for item in section_runs)
        # A generate request records its task ID before the worker receives the
        # message.  A user or polling client may therefore call resume during
        # this delivery window.  Reuse the durable task instead of publishing
        # a second task and emitting duplicate events.
        if existing.task_id and (
            existing.status == "planning"
            or (existing.status == "generating" and has_inflight_section)
        ):
            return {
                "runId": run_id,
                "status": existing.status,
                "readySections": [],
                "taskId": existing.task_id,
                "reused": True,
            }
        ready = runtime.resume(run_id)
        run = runtime.repository.get_run(run_id)
        if run is None:
            raise ReportAgentError("report run not found", code="run_not_found")
        packages = run.input_snapshot.get("packages", {})
        task_id = self._enqueue(run_id, packages)
        runtime.repository.update_run(run_id, task_id=task_id, worker_task_id=task_id)
        return {"runId": run_id, "status": "generating", "readySections": ready, "taskId": task_id}

    def pause(self, run_id: str) -> dict[str, Any]:
        run = self._runtime().pause(run_id)
        return {"runId": run_id, "status": run.status}

    def cancel(self, run_id: str) -> dict[str, Any]:
        run = self._runtime().cancel(run_id)
        return {"runId": run_id, "status": run.status}

    def regenerate_section(
        self,
        run_id: str,
        section_key: str,
        *,
        user_id: str | None = None,
        permissions: Sequence[str] = ("admin",),
    ) -> dict[str, Any]:
        self._authorize_run_project(run_id, user_id=user_id, permissions=permissions)
        runtime = self._runtime()
        ready = runtime.regenerate_from(run_id, section_key)
        run = runtime.repository.get_run(run_id)
        if run is None:
            raise ReportAgentError("report run not found", code="run_not_found")
        task_id = self._enqueue(run_id, run.input_snapshot.get("packages", {}))
        runtime.repository.update_run(run_id, task_id=task_id, worker_task_id=task_id)
        return {"runId": run_id, "readySections": ready, "taskId": task_id}

    def override_section(
        self,
        run_id: str,
        section_key: str,
        content: str,
        *,
        user_id: str | None = None,
        permissions: Sequence[str] = ("admin",),
    ) -> dict[str, Any]:
        self._authorize_run_project(run_id, user_id=user_id, permissions=permissions)
        repository = PostgresReportRuntimeRepository(self.database_url)
        repository.save_manual_override(run_id, section_key, content)
        return {"runId": run_id, "sectionKey": section_key, "manualOverride": True}

    def _authorize_run_project(
        self,
        run_id: str,
        *,
        user_id: str | None,
        permissions: Sequence[str],
    ) -> None:
        with self.session_factory() as session:
            run = session.get(ReportRunRow, run_id)
        if run is None:
            raise ReportAgentError("report run not found", code="run_not_found")
        context = ProjectContextResolver(database_url=self.database_url).resolve(
            run.project_id,
            user_id=user_id,
            permissions=permissions,
        )
        if context.status == "forbidden":
            raise ReportAgentError(
                context.message or "project access denied",
                code="project_forbidden",
            )
        if context.status != "resolved":
            raise ReportAgentError(
                context.message or "project source is unavailable",
                code="project_source_failed",
            )

    def get_run_detail(self, run_id: str) -> dict[str, Any]:
        with self.session_factory() as session:
            run = session.get(ReportRunRow, run_id)
            if run is None:
                raise ReportAgentError("report run not found", code="run_not_found")
            report = session.get(ReportRow, run.report_id)
            plan = ReportPlan.model_validate((run.input_snapshot_json or {}).get("plan", {}))
            sections = session.scalars(
                select(ReportSectionRow)
                .where(ReportSectionRow.report_version_id == run.report_version_id)
                .order_by(ReportSectionRow.order_index)
            ).all()
            section_runs = session.scalars(
                select(ReportSectionRunRow)
                .where(ReportSectionRunRow.report_run_id == run_id)
                .order_by(ReportSectionRunRow.section_key, ReportSectionRunRow.attempt)
            ).all()
            latest = {item.section_key: item for item in section_runs}
            artifacts = session.scalars(
                select(ReportArtifactRow)
                .where(ReportArtifactRow.report_run_id == run_id)
                .order_by(ReportArtifactRow.created_at)
            ).all()
            return {
                "id": run.id,
                "name": report.title if report else plan.title,
                "template": plan.template_id,
                "status": self._status_label(run.status),
                "progress": float(run.progress),
                "createdAt": run.created_at.isoformat(),
                "project": run.project_id,
                "reportVersion": run.report_version,
                "currentStage": run.current_stage,
                "error": run.error_message,
                "sections": [
                    self._section_detail(section, latest.get(section.section_key))
                    for section in sections
                ],
                "outputArtifacts": [
                    {
                        "id": item.artifact_id,
                        "type": item.artifact_type,
                        "format": item.format,
                        "status": item.status,
                    }
                    for item in artifacts
                ],
            }
