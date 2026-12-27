from __future__ import annotations

import logging
from threading import Event, Thread
from typing import Any

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class WorkflowLeaseHeartbeat:
    """Renew a workflow/node lease even while a synchronous GIS handler is busy."""

    def __init__(
        self,
        repository: Any,
        run_id: str,
        *,
        node_id: str | None = None,
        worker_task_id: str | None = None,
        worker_name: str | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repository = repository
        self.run_id = run_id
        self.node_id = node_id
        self.worker_task_id = worker_task_id
        self.worker_name = worker_name
        self._stop = Event()
        self._thread: Thread | None = None

    def __enter__(self) -> WorkflowLeaseHeartbeat:
        self._renew()
        interval = max(5, min(30, self.settings.run_lease_seconds // 3))
        self._thread = Thread(
            target=self._loop,
            args=(interval,),
            name=f"workflow-lease-{self.run_id[-8:]}",
            daemon=True,
        )
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def _loop(self, interval: int) -> None:
        while not self._stop.wait(interval):
            self._renew()

    def _renew(self) -> None:
        try:
            self.repository.heartbeat_run(
                self.run_id,
                node_id=self.node_id,
                worker_task_id=self.worker_task_id,
                worker_name=self.worker_name,
            )
        except Exception:
            logger.exception("workflow lease heartbeat failed run_id=%s", self.run_id)
