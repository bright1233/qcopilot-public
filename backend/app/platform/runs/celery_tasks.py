from __future__ import annotations

from typing import Any

from app.core.config import get_settings
from app.platform.jobs.celery_app import celery_app
from app.platform.runs import RunReconciler


@celery_app.task(name="qcopilot.platform.reconcile_runs")
def reconcile_runs_task() -> dict[str, Any]:
    return RunReconciler(settings=get_settings()).reconcile(dry_run=False)
