from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from app.platform.jobs.worker import (
    CeleryJobClient,
    WorkerConfig,
    WorkerUnavailable,
)
from app.platform.outbox import OutboxMessageInput, OutboxRepository


class CeleryWorkflowExecutor(CeleryJobClient):
    """Celery is a Node Worker backend; Workflow DAG remains QCopilot-owned."""

    def __init__(
        self,
        config: WorkerConfig | None = None,
        celery_app: Any = None,
        *,
        outbox_enabled: bool = False,
        outbox_session_factory: Callable[[], Any] | None = None,
        outbox_repository: OutboxRepository | None = None,
    ) -> None:
        super().__init__(config=config, celery_app=celery_app)
        self.outbox_enabled = outbox_enabled
        self.outbox_session_factory = outbox_session_factory
        self.outbox_repository = outbox_repository or OutboxRepository()

    def enqueue_workflow(
        self,
        *,
        workflow_run_id: str,
        workflow: dict[str, Any],
        project_id: str,
        layers: list[dict[str, Any]],
        input_values: dict[str, Any],
        initial_statuses: dict[str, str] | None = None,
    ) -> str:
        if self.outbox_enabled:
            return self._enqueue_workflow_outbox(
                workflow_run_id=workflow_run_id,
                workflow=workflow,
                project_id=project_id,
                layers=layers,
                input_values=input_values,
                initial_statuses=initial_statuses,
            )
        self.check_broker()
        self.check_worker()
        result = self._app().send_task(
            "qcopilot.workflow.execute",
            args=[workflow_run_id, workflow, project_id, layers, input_values],
            kwargs={"initial_statuses": initial_statuses or {}},
            queue=self.config.default_queue,
            task_id=f"gis_{uuid4().hex}",
        )
        return str(result.id)

    def _enqueue_workflow_outbox(
        self,
        *,
        workflow_run_id: str,
        workflow: dict[str, Any],
        project_id: str,
        layers: list[dict[str, Any]],
        input_values: dict[str, Any],
        initial_statuses: dict[str, str] | None,
    ) -> str:
        if self.outbox_session_factory is None:
            raise WorkerUnavailable("outbox requires a database session factory")
        args = [workflow_run_id, workflow, project_id, layers, input_values]
        kwargs = {"initial_statuses": initial_statuses or {}}
        payload = {"args": args, "kwargs": kwargs}
        payload_digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
        ).hexdigest()[:24]
        message = OutboxMessageInput(
            aggregate_type="workflow_run",
            aggregate_id=workflow_run_id,
            topic="qcopilot.workflow.execute",
            queue=self.config.default_queue,
            payload=payload,
            idempotency_key=f"workflow.execute:{workflow_run_id}:{payload_digest}",
        )
        with self.outbox_session_factory() as session:
            row = self.outbox_repository.enqueue(session, message)
            session.commit()
            return row.id

    def enqueue_node(
        self,
        *,
        workflow_run_id: str,
        node_id: str,
        tool_name: str,
        payload: dict[str, Any],
        qgis_required: bool = False,
    ) -> str:
        task_name = "qcopilot.workflow.node"
        result = self._app().send_task(
            task_name,
            args=[workflow_run_id, node_id, tool_name, payload],
            queue=self.config.qgis_queue if qgis_required else self.config.default_queue,
            task_id=f"gis_{uuid4().hex}",
        )
        return str(result.id)

__all__ = ["CeleryWorkflowExecutor", "WorkerConfig", "WorkerUnavailable"]
