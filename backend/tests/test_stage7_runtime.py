from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from app.reporting.domain import ReportRun, ReportSectionRun
from app.reporting.planner import ReportPlan, ReportSectionPlan
from app.reporting.runtime import ReportRunRequest, ReportRuntime


def _plan() -> ReportPlan:
    return ReportPlan(
        report_type="project_summary",
        template_id="template-1",
        template_version=1,
        title="运行时验收报告",
        sections=[
            ReportSectionPlan(
                section_key="overview",
                title="项目概况",
                level=1,
                order_index=0,
                generation_mode="generated",
            ),
            ReportSectionPlan(
                section_key="analysis",
                title="分析",
                level=1,
                order_index=1,
                generation_mode="generated",
                depends_on=["overview"],
            ),
            ReportSectionPlan(
                section_key="conclusion",
                title="结论",
                level=1,
                order_index=2,
                generation_mode="generated",
                depends_on=["analysis"],
            ),
        ],
        generation_order=["overview", "analysis", "conclusion"],
    )


class FakeRuntimeRepository:
    """Test-only durable adapter double; production runtime never uses it."""

    def __init__(self) -> None:
        self.plans: dict[str, ReportPlan] = {}
        self.runs: dict[str, ReportRun] = {}
        self.sections: dict[str, list[ReportSectionRun]] = {}
        self.manual_overrides: set[tuple[str, str]] = set()
        self.flags: dict[str, dict[str, bool]] = {}

    def create_run(self, request: ReportRunRequest, run_id: str) -> None:
        self.plans[run_id] = ReportPlan.model_validate(
            request.model_dump(mode="python", include=set(ReportPlan.model_fields))
        )
        self.runs[run_id] = ReportRun(
            id=run_id,
            report_id=request.report_id,
            report_version=request.report_version,
            project_id=request.project_id,
            task_id=request.task_id,
            status="planning",
            current_stage="planning",
            created_by=request.created_by,
            created_at=datetime.now(UTC),
        )
        self.flags[run_id] = {"pause_requested": False, "cancel_requested": False}
        self.sections[run_id] = [
            ReportSectionRun(
                id=f"section-run-{section.section_key}",
                report_run_id=run_id,
                report_section_id=f"section-{section.section_key}",
                section_key=section.section_key,
                input_snapshot={"depends_on": section.depends_on},
            )
            for section in request.sections
        ]

    def get_run(self, run_id: str) -> ReportRun | None:
        return self.runs.get(run_id)

    def get_plan(self, run_id: str) -> ReportPlan:
        return self.plans[run_id]

    def list_section_runs(self, run_id: str) -> list[ReportSectionRun]:
        return list(self.sections[run_id])

    def update_run(self, run_id: str, **changes: Any) -> None:
        for key in ("pause_requested", "cancel_requested"):
            if key in changes:
                self.flags[run_id][key] = bool(changes.pop(key))
        run = self.runs[run_id]
        for key, value in changes.items():
            setattr(run, key, value)

    def update_section(self, run_id: str, section_key: str, **changes: Any) -> None:
        item = next(
            section
            for section in self.sections[run_id]
            if section.section_key == section_key
        )
        if "output_json" in changes:
            changes["output"] = changes.pop("output_json")
        for key, value in changes.items():
            setattr(item, key, value)

    def section_manual_override(self, run_id: str, section_key: str) -> bool:
        return (run_id, section_key) in self.manual_overrides


def _request() -> ReportRunRequest:
    return ReportRunRequest(
        **_plan().model_dump(),
        report_id="report-runtime-test",
        report_version=1,
        report_version_id="report-version-runtime-test",
        project_id="project-runtime-test",
        created_by="test",
    )


def test_runtime_schedules_dag_once_and_completes_without_rerunning_sections() -> None:
    repository = FakeRuntimeRepository()
    runtime = ReportRuntime(repository)
    run = runtime.create_run(_request())

    assert runtime.ready_sections(run.id) == ["overview"]
    assert runtime.ready_sections(run.id) == []
    runtime.mark_section_completed(run.id, "overview", output={"source_refs": ["data-1"]})
    assert runtime.ready_sections(run.id) == ["analysis"]
    runtime.mark_section_completed(run.id, "analysis")
    assert runtime.ready_sections(run.id) == ["conclusion"]
    runtime.mark_section_completed(run.id, "conclusion")

    assert repository.get_run(run.id).status == "completed"
    assert all(item.attempt == 1 for item in repository.list_section_runs(run.id))
    assert runtime.ready_sections(run.id) == []


def test_runtime_restart_recovery_requeues_interrupted_work_and_preserves_completed() -> None:
    repository = FakeRuntimeRepository()
    runtime = ReportRuntime(repository)
    run = runtime.create_run(_request())
    runtime.ready_sections(run.id)
    runtime.mark_section_completed(run.id, "overview")
    runtime.ready_sections(run.id)
    repository.update_section(run.id, "analysis", status="generating")

    recovered = runtime.recover_after_restart(run.id)

    assert recovered == ["analysis"]
    assert repository.sections[run.id][0].status == "completed"
    assert repository.sections[run.id][1].status == "ready"


def test_runtime_pause_resume_cancel_and_retry_are_stateful() -> None:
    repository = FakeRuntimeRepository()
    runtime = ReportRuntime(repository)
    run = runtime.create_run(_request())
    runtime.ready_sections(run.id)

    assert runtime.pause(run.id).status == "paused"
    assert runtime.ready_sections(run.id) == []
    assert runtime.resume(run.id) == ["overview"]

    runtime.mark_section_failed(
        run.id,
        "overview",
        error_code="llm_transient",
        error_message="temporary provider failure",
    )
    retry = runtime.retry_section(run.id, "overview")
    assert retry.attempt == 2
    runtime.mark_section_failed(
        run.id,
        "overview",
        error_code="missing_source",
        error_message="source is required",
    )
    with pytest.raises(ValueError, match="not automatically retryable"):
        runtime.retry_section(run.id, "overview")

    assert runtime.cancel(run.id).status == "cancelled"
    assert runtime.ready_sections(run.id) == []


def test_runtime_partial_regeneration_respects_manual_override() -> None:
    repository = FakeRuntimeRepository()
    runtime = ReportRuntime(repository)
    run = runtime.create_run(_request())
    for key in ("overview", "analysis", "conclusion"):
        repository.update_section(run.id, key, status="completed")
    repository.manual_overrides.add((run.id, "analysis"))

    ready = runtime.regenerate_from(run.id, "overview")

    assert set(ready) == {"overview", "conclusion"}
    assert repository.sections[run.id][0].status == "ready"
    assert repository.sections[run.id][1].status == "completed"
    assert repository.sections[run.id][2].status == "ready"
