"""Durable in-memory representation of a workflow run."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.workflow.schemas import LayerDescriptor, WorkflowDefinition


@dataclass
class WorkflowRunState:
    id: str
    definition: WorkflowDefinition
    project_id: str
    status: str = "pending"
    progress: float = 0
    confirmation_passed: bool = False
    node_statuses: dict[str, str] = field(default_factory=dict)
    # Domain-local scratch state is kept separate from the global run
    # projection. It contains bounded validation/replanning metadata only.
    local_state: dict[str, dict[str, Any]] = field(default_factory=dict)
    artifacts: dict[str, Any] = field(default_factory=dict)
    layers: list[LayerDescriptor] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    executor: str = "local"
    worker_task_id: str | None = None
    worker_name: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: int | None = None
