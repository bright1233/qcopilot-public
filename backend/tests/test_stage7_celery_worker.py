from __future__ import annotations

from app.reporting.celery_tasks import generate_report_task
from app.reporting.planner import ReportSectionPlan
from app.reporting.runtime import ReportRuntime
from app.reporting.section_generator import SectionEvidencePackage
from app.workflow.celery_app import celery_app
from tests.test_stage7_runtime import FakeRuntimeRepository, _request


def test_report_worker_is_routed_to_report_queue() -> None:
    routes = celery_app.conf.task_routes
    assert routes["qcopilot.report.generate"]["queue"] == "report.default"
    assert routes["qcopilot.report.render_pdf"]["queue"] == "report.render"


def test_report_worker_generates_only_from_supplied_evidence_package(monkeypatch) -> None:
    repository = FakeRuntimeRepository()
    runtime = ReportRuntime(repository)
    run = runtime.create_run(_request())
    monkeypatch.setattr("app.reporting.celery_tasks._report_runtime", lambda: runtime)

    package = SectionEvidencePackage(section_key="overview")
    result = generate_report_task.run(run.id, {"overview": package.model_dump(mode="json")})

    assert result["generated_sections"] == ["overview"]
    assert repository.sections[run.id][0].status == "completed"
    assert repository.sections[run.id][1].status == "pending"


def test_report_worker_persists_waiting_dependency_when_package_is_missing(monkeypatch) -> None:
    repository = FakeRuntimeRepository()
    runtime = ReportRuntime(repository)
    run = runtime.create_run(_request())
    monkeypatch.setattr("app.reporting.celery_tasks._report_runtime", lambda: runtime)

    result = generate_report_task.run(run.id, None)

    assert result["status"] == "waiting_dependency"
    assert result["waiting_sections"] == ["overview"]
    assert repository.sections[run.id][0].status == "waiting_source"
    assert repository.get_run(run.id).status == "waiting_dependency"


def test_report_worker_rejects_a_package_without_required_source(monkeypatch) -> None:
    repository = FakeRuntimeRepository()
    runtime = ReportRuntime(repository)
    request = _request().model_copy(
        update={
            "sections": [
                ReportSectionPlan(
                    section_key="overview",
                    title="项目概况",
                    level=1,
                    order_index=0,
                    generation_mode="generated",
                    required_sources=["data_query"],
                )
            ],
            "generation_order": ["overview"],
        }
    )
    run = runtime.create_run(request)
    monkeypatch.setattr("app.reporting.celery_tasks._report_runtime", lambda: runtime)

    package = SectionEvidencePackage(section_key="overview")
    result = generate_report_task.run(
        run.id, {"overview": package.model_dump(mode="json")}
    )

    assert result["status"] == "waiting_dependency"
    assert repository.sections[run.id][0].status == "waiting_source"
