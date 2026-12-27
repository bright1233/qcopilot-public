"""Dispatch durable outbox messages to the platform JobBus."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.core.metrics import metrics_registry
from app.db.models import OutboxMessage
from app.platform.outbox.repository import OutboxRepository


class OutboxDispatcher:
    def __init__(
        self,
        session_factory: Callable[[], Any],
        job_client: Any,
        repository: OutboxRepository | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.job_client = job_client
        self.repository = repository or OutboxRepository()

    def dispatch_once(self, *, limit: int = 50) -> int:
        """Claim and dispatch one batch; delivery state is committed per row."""

        with self.session_factory() as session:
            rows = self.repository.claim(session, limit=limit)
            session.commit()

        delivered = 0
        for row in rows:
            try:
                task_id = self.job_client.send_task(
                    row.topic,
                    args=list(row.payload_json.get("args", [])),
                    kwargs=dict(row.payload_json.get("kwargs", {})),
                    queue=row.queue,
                    task_id=row.id,
                )
            except Exception as exc:
                metrics_registry.inc(
                    "qcopilot_outbox_retries_total",
                    labels={"topic": row.topic, "queue": row.queue},
                )
                with self.session_factory() as session:
                    current = session.get(OutboxMessage, row.id)
                    if current is not None:
                        self.repository.mark_retry(session, current, str(exc))
                        session.commit()
                continue

            with self.session_factory() as session:
                current = session.get(OutboxMessage, row.id)
                if current is not None:
                    current.payload_json = {
                        **current.payload_json,
                        "task_id": task_id,
                    }
                    self.repository.mark_delivered(session, current)
                    session.commit()
            delivered += 1
            metrics_registry.inc(
                "qcopilot_outbox_delivered_total",
                labels={"topic": row.topic, "queue": row.queue},
            )
        return delivered


__all__ = ["OutboxDispatcher"]
