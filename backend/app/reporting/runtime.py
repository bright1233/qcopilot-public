"""Persisted ReportRun runtime and Section DAG scheduler."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import ReportRun as ReportRunRow
from app.db.models import ReportSection as ReportSectionRow
from app.db.models import ReportSectionRun as ReportSectionRunRow
from app.db.session import build_engine
from app.reporting.domain import ReportRun, ReportSectionRun, SourceRef
from app.reporting.events import ReportEventSink
from app.reporting.planner import ReportPlan, SectionDependencyGraph
from app.reporting.section_generator import ContentBlock, ReportContentIR


class ReportRunRequest(ReportPlan):
    """Structured input for creating a persisted report run."""

    report_id: str = Field(min_length=1)
    report_version: int = Field(ge=1)
    report_version_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    task_id: str | None = None
    run_id: str | None = None
    created_by: str = "system"
    packages: dict[str, dict[str, Any]] = Field(default_factory=dict)


class ReportRuntimeRepository(Protocol):
    def create_run(self, request: ReportRunRequest, run_id: str) -> None: ...

    def get_run(self, run_id: str) -> ReportRun | None: ...

    def get_plan(self, run_id: str) -> ReportPlan: ...

    def list_section_runs(self, run_id: str) -> list[ReportSectionRun]: ...

    def update_run(self, run_id: str, **changes: Any) -> None: ...

    def update_section(self, run_id: str, section_key: str, **changes: Any) -> None: ...

    def section_manual_override(self, run_id: str, section_key: str) -> bool: ...

    def save_manual_override(self, run_id: str, section_key: str, content: str) -> None: ...


class PostgresReportRuntimeRepository:
    """PostgreSQL adapter for ReportRun and SectionRun state."""

    def __init__(
        self,
        database_url: str | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        engine = build_engine(database_url or self.settings.database_url, settings=self.settings)
        self.session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def create_run(self, request: ReportRunRequest, run_id: str) -> None:
        now = datetime.now(UTC)
        with self.session_factory() as session:
            if session.get(ReportRunRow, run_id) is not None:
                raise ValueError(f"report run already exists: {run_id}")
            plan_snapshot = request.model_dump(
                mode="json", include=set(ReportPlan.model_fields)
            )
            session.add(
                ReportRunRow(
                    id=run_id,
                    report_id=request.report_id,
                    report_version=request.report_version,
                    report_version_id=request.report_version_id,
                    project_id=request.project_id,
                    task_id=request.task_id,
                    status="planning",
                    progress=0,
                    current_stage="planning",
                    input_snapshot_json={
                        "plan": plan_snapshot,
                        "packages": request.packages,
                        "report_version_id": request.report_version_id,
                    },
                    output_artifacts_json={},
                    created_by=request.created_by,
                    created_at=now,
                    updated_at=now,
                )
            )
            section_ids: dict[str, str] = {}
            for section in request.sections:
                existing = session.scalar(
                    select(ReportSectionRow).where(
                        ReportSectionRow.report_version_id == request.report_version_id,
                        ReportSectionRow.section_key == section.section_key,
                    )
                )
                if existing is None:
                    existing = ReportSectionRow(
                        id=f"report_section_{uuid4().hex[:16]}",
                        report_version_id=request.report_version_id,
                        section_key=section.section_key,
                        parent_section_key=None,
                        title=section.title,
                        level=section.level,
                        order_index=section.order_index,
                        generation_mode=section.generation_mode,
                        required_sources_json=section.required_sources,
                        required_artifacts_json=section.required_artifacts,
                        required_tables_json=section.required_tables,
                        status="pending",
                        content_json={},
                        content_text="",
                        manual_override=False,
                        validation_json={},
                    )
                    session.add(existing)
                    session.flush()
                section_ids[section.section_key] = existing.id
                session.add(
                    ReportSectionRunRow(
                        id=f"report_section_run_{uuid4().hex[:16]}",
                        report_run_id=run_id,
                        report_section_id=existing.id,
                        section_key=section.section_key,
                        status="pending",
                        progress=0,
                        attempt=1,
                        input_snapshot_json={
                            "depends_on": section.depends_on,
                            "generation_mode": section.generation_mode,
                        },
                        output_json={},
                    )
                )
            session.commit()

    def get_run(self, run_id: str) -> ReportRun | None:
        with self.session_factory() as session:
            row = session.get(ReportRunRow, run_id)
            return self._run(row) if row is not None else None

    def get_plan(self, run_id: str) -> ReportPlan:
        with self.session_factory() as session:
            row = session.get(ReportRunRow, run_id)
            if row is None:
                raise KeyError(f"report run not found: {run_id}")
            raw_plan = (row.input_snapshot_json or {}).get("plan")
            if not raw_plan:
                raise ValueError(f"report run has no persisted plan: {run_id}")
            return ReportPlan.model_validate(raw_plan)

    def list_section_runs(self, run_id: str) -> list[ReportSectionRun]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(ReportSectionRunRow)
                .where(ReportSectionRunRow.report_run_id == run_id)
                .order_by(ReportSectionRunRow.section_key, ReportSectionRunRow.attempt)
            ).all()
            return [self._section_run(row) for row in rows]

    def update_run(self, run_id: str, **changes: Any) -> None:
        with self.session_factory() as session:
            row = session.get(ReportRunRow, run_id)
            if row is None:
                raise KeyError(f"report run not found: {run_id}")
            for key, value in changes.items():
                if hasattr(row, key):
                    setattr(row, key, value)
            row.updated_at = datetime.now(UTC)
            session.commit()

    def update_section(self, run_id: str, section_key: str, **changes: Any) -> None:
        with self.session_factory() as session:
            row = session.scalar(
                select(ReportSectionRunRow)
                .where(
                    ReportSectionRunRow.report_run_id == run_id,
                    ReportSectionRunRow.section_key == section_key,
                )
                .order_by(ReportSectionRunRow.attempt.desc())
                .limit(1)
            )
            if row is None:
                raise KeyError(f"section run not found: {run_id}/{section_key}")
            for key, value in changes.items():
                if hasattr(row, key):
                    setattr(row, key, value)
            session.commit()

    def section_manual_override(self, run_id: str, section_key: str) -> bool:
        with self.session_factory() as session:
            run = session.get(ReportRunRow, run_id)
            if run is None:
                raise KeyError(run_id)
            row = session.scalar(
                select(ReportSectionRow).where(
                    ReportSectionRow.report_version_id == run.report_version_id,
                    ReportSectionRow.section_key == section_key,
                )
            )
            return bool(row.manual_override) if row is not None else False

    def save_manual_override(self, run_id: str, section_key: str, content: str) -> None:
        with self.session_factory() as session:
            run = session.get(ReportRunRow, run_id)
            if run is None:
                raise KeyError(run_id)
            row = session.scalar(
                select(ReportSectionRow).where(
                    ReportSectionRow.report_version_id == run.report_version_id,
                    ReportSectionRow.section_key == section_key,
                )
            )
            if row is None:
                raise KeyError(f"section not found: {run_id}/{section_key}")
            latest_run = session.scalar(
                select(ReportSectionRunRow)
                .where(
                    ReportSectionRunRow.report_run_id == run_id,
                    ReportSectionRunRow.section_key == section_key,
                )
                .order_by(ReportSectionRunRow.attempt.desc())
                .limit(1)
            )
            content = ReportContentIR(
                section_key=section_key,
                title=row.title,
                blocks=[
                    ContentBlock(block_type="heading", text=row.title),
                    ContentBlock(
                        block_type="paragraph",
                        text=content,
                        source_refs=[
                            SourceRef(
                                source_type="manual_user_input",
                                source_id=f"{run_id}:{section_key}:override",
                                permission_context=f"project:{run.project_id}",
                            )
                        ],
                    ),
                ],
                source_refs=[
                    SourceRef(
                        source_type="manual_user_input",
                        source_id=f"{run_id}:{section_key}:override",
                        permission_context=f"project:{run.project_id}",
                    )
                ],
            )
            row.manual_override = True
            row.content_text = content.blocks[-1].text
            row.content_json = {
                "manual_text": content.blocks[-1].text,
                "content": content.model_dump(mode="json"),
            }
            row.status = "completed"
            if latest_run is not None:
                latest_run.status = "completed"
                latest_run.progress = 100
                latest_run.output_json = {
                    "content": content.model_dump(mode="json"),
                    "source_refs": [
                        ref.model_dump(mode="json") for ref in content.source_refs
                    ],
                    "manual_override": True,
                }
            session.commit()

    @staticmethod
    def _run(row: ReportRunRow) -> ReportRun:
        return ReportRun(
            id=row.id,
            report_id=row.report_id,
            report_version=row.report_version,
            project_id=row.project_id,
            task_id=row.task_id,
            status=row.status,
            progress=float(row.progress),
            current_stage=row.current_stage,
            created_at=row.created_at,
            started_at=row.started_at,
            completed_at=row.completed_at,
            input_snapshot=row.input_snapshot_json or {},
            output_artifacts=row.output_artifacts_json or {},
            error_code=row.error_code,
            error_message=row.error_message,
            created_by=row.created_by,
        )

    @staticmethod
    def _section_run(row: ReportSectionRunRow) -> ReportSectionRun:
        return ReportSectionRun(
            id=row.id,
            report_run_id=row.report_run_id,
            report_section_id=row.report_section_id,
            section_key=row.section_key,
            status=row.status,
            progress=float(row.progress),
            attempt=row.attempt,
            input_snapshot=row.input_snapshot_json or {},
            output=row.output_json or {},
            error_code=row.error_code,
            error_message=row.error_message,
            started_at=row.started_at,
            completed_at=row.completed_at,
        )


class SectionScheduler:
    """Find independently runnable sections without executing them."""

    def ready(
        self,
        plan: ReportPlan,
        section_runs: list[ReportSectionRun],
        *,
        manual_overrides: set[str] | None = None,
    ) -> list[str]:
        statuses = {item.section_key: item.status for item in section_runs}
        overrides = manual_overrides or set()
        result: list[str] = []
        for section_key in plan.generation_order:
            status = statuses.get(section_key, "pending")
            if status != "pending" or section_key in overrides:
                continue
            section = next(item for item in plan.sections if item.section_key == section_key)
            if all(statuses.get(dep) in {"completed", "skipped"} for dep in section.depends_on):
                result.append(section_key)
        return result


class ReportRuntime:
    """Runtime façade; all durable state is delegated to the repository."""

    RETRYABLE_ERROR_CODES = {
        "llm_transient",
        "temporary_storage",
        "temporary_renderer",
        "temporary_pdf",
    }

    def __init__(
        self,
        repository: ReportRuntimeRepository | None = None,
        event_repository: ReportEventSink | None = None,
    ) -> None:
        self.repository = repository or PostgresReportRuntimeRepository()
        self.event_repository = event_repository
        self.scheduler = SectionScheduler()

    def create_run(self, request: ReportRunRequest) -> ReportRun:
        run_id = request.run_id or f"report_run_{uuid4().hex[:16]}"
        self.repository.create_run(request, run_id)
        run = self.repository.get_run(run_id)
        if run is None:
            raise RuntimeError(f"report run was not persisted: {run_id}")
        self._emit(run_id, "report.created", {"status": run.status}, run.task_id)
        return run

    def ready_sections(self, run_id: str) -> list[str]:
        run = self._require_run(run_id)
        if run.status in {
            "paused",
            "cancelled",
            "completed",
            "failed",
            "waiting_dependency",
            "waiting_user",
        }:
            return []
        plan = self.repository.get_plan(run_id)
        section_runs = self.repository.list_section_runs(run_id)
        manual = {
            item.section_key
            for item in section_runs
            if self.repository.section_manual_override(run_id, item.section_key)
        }
        ready = self.scheduler.ready(plan, section_runs, manual_overrides=manual)
        for section_key in ready:
            self.repository.update_section(run_id, section_key, status="ready", progress=0)
        if ready and run.status == "planning":
            self.repository.update_run(
                run_id,
                status="generating",
                current_stage="section_scheduling",
                started_at=run.started_at or datetime.now(UTC),
            )
        if ready:
            self._emit(run_id, "report.sections.ready", {"section_keys": ready}, run.task_id)
        return ready

    def mark_section_waiting(
        self,
        run_id: str,
        section_key: str,
        *,
        status: str,
        message: str,
        output: dict[str, Any] | None = None,
    ) -> None:
        if status not in {"waiting_source", "waiting_user"}:
            raise ValueError("waiting status must be waiting_source or waiting_user")
        run_status = "waiting_user" if status == "waiting_user" else "waiting_dependency"
        self.repository.update_section(
            run_id,
            section_key,
            status=status,
            progress=0,
            output_json=output or {},
            error_code="missing_requirement",
            error_message=message,
        )
        self.repository.update_run(
            run_id,
            status=run_status,
            current_stage="waiting_requirement",
            error_code="missing_requirement",
            error_message=message,
        )
        self._emit(
            run_id,
            "report.section.waiting",
            {"section_key": section_key, "status": status, "message": message},
            self._require_run(run_id).task_id,
        )

    def recover_after_restart(self, run_id: str) -> list[str]:
        """Recover an interrupted run after a worker or backend restart.

        A section that was being generated when the process disappeared is
        returned to the durable pending state.  Sections already marked ready
        remain queued and are returned for redelivery.  Completed sections are
        never scheduled again.
        """
        run = self._require_run(run_id)
        if run.status in {
            "cancelled",
            "completed",
            "waiting_dependency",
            "waiting_user",
        }:
            return []
        for section in self.repository.list_section_runs(run_id):
            if section.status == "generating":
                self.repository.update_section(
                    run_id,
                    section.section_key,
                    status="pending",
                    progress=0,
                    error_code="worker_restart",
                    error_message="section returned to pending after worker restart",
                )
        self.repository.update_run(
            run_id,
            status="generating",
            current_stage="recovered",
            pause_requested=False,
        )
        current = self.repository.list_section_runs(run_id)
        ready = [
            item.section_key
            for item in current
            if item.status == "ready"
            and not self.repository.section_manual_override(run_id, item.section_key)
        ]
        result = ready + self.ready_sections(run_id)
        if result:
            self._emit(run_id, "report.recovered", {"section_keys": result}, run.task_id)
        return result

    def mark_section_completed(
        self, run_id: str, section_key: str, *, output: dict[str, Any] | None = None
    ) -> None:
        self.repository.update_section(
            run_id,
            section_key,
            status="completed",
            progress=100,
            output_json=output or {},
            completed_at=datetime.now(UTC),
        )
        self._emit(
            run_id,
            "report.section.completed",
            {"section_key": section_key},
            self._require_run(run_id).task_id,
        )
        self._complete_if_ready(run_id)

    def mark_section_failed(
        self,
        run_id: str,
        section_key: str,
        *,
        error_code: str,
        error_message: str,
        output: dict[str, Any] | None = None,
    ) -> None:
        self.repository.update_section(
            run_id,
            section_key,
            status="failed",
            error_code=error_code,
            error_message=error_message,
            output_json=output or {},
        )
        self.repository.update_run(
            run_id,
            status="failed",
            current_stage="section_failed",
            error_code=error_code,
            error_message=error_message,
        )
        self._emit(
            run_id,
            "report.section.failed",
            {"section_key": section_key, "error_code": error_code},
            self._require_run(run_id).task_id,
        )

    def mark_source_conflict(self, run_id: str, message: str) -> None:
        """Stop report completion when cross-section sources disagree."""

        self.repository.update_run(
            run_id,
            status="waiting_user",
            current_stage="cross_section_validation",
            error_code="source_conflict",
            error_message=message,
        )
        self._emit(
            run_id,
            "report.source.conflict",
            {"message": message},
            self._require_run(run_id).task_id,
        )

    def retry_section(self, run_id: str, section_key: str) -> ReportSectionRun:
        section = next(
            (
                item
                for item in self.repository.list_section_runs(run_id)
                if item.section_key == section_key
            ),
            None,
        )
        if section is None:
            raise KeyError(f"section run not found: {run_id}/{section_key}")
        if section.status != "failed" or section.error_code not in self.RETRYABLE_ERROR_CODES:
            raise ValueError("section failure is not automatically retryable")
        self.repository.update_section(
            run_id,
            section_key,
            status="pending",
            progress=0,
            attempt=section.attempt + 1,
            error_code=None,
            error_message=None,
        )
        self.repository.update_run(run_id, status="generating", current_stage="retry")
        self._emit(
            run_id,
            "report.section.retrying",
            {"section_key": section_key, "attempt": section.attempt + 1},
            self._require_run(run_id).task_id,
        )
        return next(
            item
            for item in self.repository.list_section_runs(run_id)
            if item.section_key == section_key
        )

    def pause(self, run_id: str) -> ReportRun:
        self._require_run(run_id)
        self.repository.update_run(
            run_id,
            status="paused",
            current_stage="paused",
            pause_requested=True,
        )
        self._emit(run_id, "report.paused", {}, self._require_run(run_id).task_id)
        return self._require_run(run_id)

    def resume(self, run_id: str) -> list[str]:
        run = self._require_run(run_id)
        if run.status == "completed":
            return []
        if run.status in {"waiting_dependency", "waiting_user"}:
            for section in self.repository.list_section_runs(run_id):
                if section.status in {"waiting_source", "waiting_user"}:
                    self.repository.update_section(
                        run_id,
                        section.section_key,
                        status="pending",
                        progress=0,
                        error_code=None,
                        error_message=None,
                    )
        self.repository.update_run(
            run_id,
            status="generating",
            current_stage="resumed",
            pause_requested=False,
        )
        queued = [
            item.section_key
            for item in self.repository.list_section_runs(run_id)
            if item.status == "ready"
            and not self.repository.section_manual_override(run_id, item.section_key)
        ]
        result = queued + self.ready_sections(run_id)
        self._emit(run_id, "report.resumed", {"section_keys": result}, run.task_id)
        return result

    def cancel(self, run_id: str) -> ReportRun:
        self._require_run(run_id)
        for section in self.repository.list_section_runs(run_id):
            if section.status in {"pending", "ready", "waiting_source", "waiting_user"}:
                self.repository.update_section(run_id, section.section_key, status="skipped")
        self.repository.update_run(
            run_id,
            status="cancelled",
            current_stage="cancelled",
            cancel_requested=True,
            completed_at=datetime.now(UTC),
        )
        self._emit(run_id, "report.cancelled", {}, self._require_run(run_id).task_id)
        return self._require_run(run_id)

    def regenerate_from(self, run_id: str, section_key: str) -> list[str]:
        plan = self.repository.get_plan(run_id)
        graph = SectionDependencyGraph(plan.sections)
        affected = {section_key, *graph.dependents_of(section_key)}
        for key in plan.generation_order:
            if key not in affected or self.repository.section_manual_override(run_id, key):
                continue
            self.repository.update_section(run_id, key, status="pending", progress=0)
        self.repository.update_run(
            run_id,
            status="generating",
            current_stage="partial_regeneration",
        )
        ready = self.ready_sections(run_id)
        self._emit(
            run_id,
            "report.partial_regeneration",
            {"section_key": section_key, "affected_sections": sorted(affected)},
            self._require_run(run_id).task_id,
        )
        return ready

    def _complete_if_ready(self, run_id: str) -> None:
        self._require_run(run_id)
        section_runs = self.repository.list_section_runs(run_id)
        if section_runs and all(item.status in {"completed", "skipped"} for item in section_runs):
            self.repository.update_run(
                run_id,
                status="completed",
                progress=100,
                current_stage="completed",
                completed_at=datetime.now(UTC),
            )
            self._emit(run_id, "report.completed", {}, self._require_run(run_id).task_id)

    def _emit(
        self,
        run_id: str,
        event_type: str,
        data: dict[str, Any],
        task_id: str | None,
    ) -> None:
        if self.event_repository is not None:
            self.event_repository.record(run_id, event_type, data, task_id)

    def _require_run(self, run_id: str) -> ReportRun:
        run = self.repository.get_run(run_id)
        if run is None:
            raise KeyError(f"report run not found: {run_id}")
        return run
