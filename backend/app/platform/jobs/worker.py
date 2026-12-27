"""Generic Celery broker and worker client owned by the platform layer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import uuid4


class WorkerUnavailable(RuntimeError):
    """Raised when the configured broker or worker route is unavailable."""


@dataclass(frozen=True)
class WorkerConfig:
    broker_url: str = "amqp://guest:guest@localhost:5672//"
    default_queue: str = "gis.default"
    qgis_queue: str = "gis.qgis"


class CeleryJobClient:
    """Shared lifecycle and transport operations for Celery-backed jobs."""

    def __init__(self, config: WorkerConfig | None = None, celery_app: Any = None) -> None:
        self.config = config or WorkerConfig()
        self._celery = celery_app

    @property
    def available(self) -> bool:
        if self._celery is not None:
            return True
        try:
            import celery  # noqa: F401
        except ImportError:
            return False
        return True

    def _app(self) -> Any:
        if self._celery is not None:
            return self._celery
        try:
            import celery  # noqa: F401
        except ImportError as exc:
            raise WorkerUnavailable("Celery is not installed") from exc
        from app.platform.jobs.celery_app import create_celery_app

        self._celery = create_celery_app()
        return self._celery

    def check_broker(self) -> None:
        """Open a broker connection and fail closed if it is unavailable."""

        try:
            with self._app().connection_for_write() as connection:
                connection.ensure_connection(max_retries=0)
        except Exception as exc:
            raise WorkerUnavailable("Celery broker unavailable") from exc

    def inspect_workers(self) -> tuple[dict[str, Any], dict[str, Any]]:
        try:
            inspect = self._app().control.inspect(timeout=1)
            return inspect.ping() or {}, inspect.active_queues() or {}
        except Exception as exc:
            raise WorkerUnavailable("Celery worker inspection failed") from exc

    def check_worker(self) -> None:
        workers, _queues = self.inspect_workers()
        if not workers:
            raise WorkerUnavailable("Celery worker unavailable")

    def send_task(
        self,
        task_name: str,
        *,
        args: list[Any] | None = None,
        kwargs: dict[str, Any] | None = None,
        queue: str | None = None,
        task_id: str | None = None,
    ) -> str:
        app = self._app()
        if not hasattr(app, "send_task"):
            raise WorkerUnavailable("Celery application does not provide send_task")
        result = app.send_task(
            task_name,
            args=args or [],
            kwargs=kwargs or {},
            queue=queue,
            task_id=task_id or f"job_{uuid4().hex}",
        )
        return str(result.id)

    def revoke_pending(self, task_id: str) -> None:
        app = self._app()
        if not hasattr(app, "control"):
            raise WorkerUnavailable("Celery application does not provide control.revoke")
        app.control.revoke(task_id)


__all__ = ["CeleryJobClient", "WorkerConfig", "WorkerUnavailable"]

