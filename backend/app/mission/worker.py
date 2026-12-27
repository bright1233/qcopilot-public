from __future__ import annotations

from typing import Any

from app.core.config import Settings, get_settings
from app.platform.jobs.celery_app import celery_app


class MissionWorkerUnavailable(RuntimeError):
    """Raised when the platform Mission execution route is not available."""


class MissionWorker:
    """Compatibility boundary for direct Mission dispatch.

    New API paths use the transactional Outbox.  This class remains for
    operator scripts and older integrations and targets the platform default
    queue rather than the retired ``mission.default`` queue.
    """

    def __init__(self, app: Any | None = None, *, settings: Settings | None = None) -> None:
        self.app = app or celery_app
        self.settings = settings or get_settings()

    def check_worker(self) -> dict[str, Any]:
        try:
            inspector = self.app.control.inspect(timeout=1)
            workers = inspector.ping() or {}
            queues = inspector.active_queues() or {}
        except Exception as exc:  # pragma: no cover - broker failure is environment-specific
            raise MissionWorkerUnavailable("default mission worker is unavailable") from exc
        active = {
            name: sorted(
                str(queue.get("name"))
                for queue in values
                if queue.get("name")
            )
            for name, values in queues.items()
        }
        ready = any(self.settings.celery_default_queue in names for names in active.values())
        if not ready:
            raise MissionWorkerUnavailable("default queue is not being consumed")
        return {"ready": True, "workers": sorted(workers), "queues": active}

    def enqueue(
        self,
        run_id: str,
        *,
        calls_by_step: dict[str, list[dict[str, Any]]] | None = None,
        context: dict[str, Any],
        permission_snapshot: dict[str, Any],
        input_refs_by_step: dict[str, list[dict[str, Any]]] | None = None,
    ) -> str:
        self.check_worker()
        result = self.app.send_task(
            "qcopilot.mission.schedule",
            kwargs={
                "run_id": run_id,
                "calls_by_step": calls_by_step or {},
                "context": context,
                "permission_snapshot": permission_snapshot,
                "input_refs_by_step": input_refs_by_step or {},
            },
            queue=self.settings.celery_default_queue,
        )
        return str(result.id)
