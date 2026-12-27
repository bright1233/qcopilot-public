"""Shared Celery application for all QCopilot worker roles.

The task bus belongs to the platform layer.  Domain packages register their
tasks through stable task names, but do not own the Celery application.
"""

from __future__ import annotations

import os
from time import monotonic

from celery import Celery
from celery.signals import task_failure, task_postrun, task_prerun

from app.core.config import Settings, get_settings
from app.core.metrics import metrics_registry

_TASK_STARTS: dict[str, float] = {}


def _task_label(task: object) -> str:
    return str(getattr(task, "name", "unknown"))


@task_prerun.connect
def _record_task_start(task_id: str | None = None, task: object | None = None, **_: object) -> None:
    if task_id:
        _TASK_STARTS[task_id] = monotonic()
        if len(_TASK_STARTS) > 10000:
            _TASK_STARTS.pop(next(iter(_TASK_STARTS)))
    metrics_registry.inc("qcopilot_celery_tasks_total", labels={"task": _task_label(task)})


@task_postrun.connect
def _record_task_finish(
    task_id: str | None = None, task: object | None = None, **_: object
) -> None:
    if task_id:
        started = _TASK_STARTS.pop(task_id, None)
        if started is not None:
            metrics_registry.observe(
                "qcopilot_celery_task_duration_ms",
                (monotonic() - started) * 1000,
                labels={"task": _task_label(task)},
            )


@task_failure.connect
def _record_task_failure(task: object | None = None, **_: object) -> None:
    metrics_registry.inc("qcopilot_celery_task_failures_total", labels={"task": _task_label(task)})


def create_celery_app(settings: Settings | None = None) -> Celery:
    config = settings or get_settings()
    worker_role = os.getenv("QCOPILOT_CELERY_WORKER_ROLE", "default")
    include = (
        ["app.workflow.qgis_tasks"]
        if worker_role == "qgis"
        else [
            config.celery_task_module,
            "app.mission.celery_tasks",
            "app.reporting.celery_tasks",
            "app.mcp.celery_tasks",
            "app.rag.ingestion.celery_tasks",
            "app.memory.celery_tasks",
            "app.platform.runs.celery_tasks",
        ]
    )
    app = Celery(
        "qcopilot_gis",
        broker=config.celery_broker_url,
        include=include,
    )
    app.conf.update(
        task_default_queue=config.celery_default_queue,
        task_routes={
            "qcopilot.workflow.execute": {"queue": config.celery_default_queue},
            "qcopilot.workflow.node": {"queue": config.celery_default_queue},
            "qcopilot.workflow.qgis": {"queue": config.celery_qgis_queue},
            "qcopilot.workflow.qgis_health": {"queue": config.celery_qgis_queue},
            "qcopilot.workflow.health": {"queue": config.celery_default_queue},
            "qcopilot.report.generate": {"queue": config.celery_report_queue},
            "qcopilot.report.render_pdf": {"queue": config.celery_report_render_queue},
            "qcopilot.report.health": {"queue": config.celery_report_queue},
            "qcopilot.mcp.local.health": {"queue": config.celery_mcp_queue},
            "qcopilot.mcp.local.test": {"queue": config.celery_mcp_queue},
            "qcopilot.mcp.local.sync": {"queue": config.celery_mcp_queue},
            "qcopilot.mcp.local.execute": {"queue": config.celery_mcp_queue},
            "qcopilot.knowledge.ingest": {"queue": config.celery_knowledge_queue},
            "qcopilot.knowledge.continue_review": {"queue": config.celery_knowledge_queue},
            "qcopilot.knowledge.health": {"queue": config.celery_knowledge_queue},
            "qcopilot.memory.extract": {"queue": config.celery_default_queue},
            "qcopilot.memory.embed": {"queue": config.celery_default_queue},
            "qcopilot.platform.reconcile_runs": {"queue": config.celery_default_queue},
            "qcopilot.mission.schedule": {"queue": config.celery_default_queue},
            "qcopilot.mission.health": {"queue": config.celery_default_queue},
            "qcopilot.mission.capability_probe": {"queue": config.celery_default_queue},
        },
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        result_backend="rpc://",
        task_track_started=True,
        worker_send_task_events=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        beat_schedule={
            "reconcile-expired-runs": {
                "task": "qcopilot.platform.reconcile_runs",
                "schedule": config.run_reconcile_interval_seconds,
            }
        },
    )
    return app


celery_app = create_celery_app()

__all__ = ["celery_app", "create_celery_app"]
