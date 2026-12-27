from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.workflow.schemas import ExecutionEvent


class MemoryTaskEventSink:
    """Small test/dev sink with the same sequence contract as MockRepository TaskEvent."""

    def __init__(self) -> None:
        self.events: dict[str, list[dict[str, Any]]] = {}

    def record_event(self, task_id: str, event_type: str, data: dict[str, Any]) -> int:
        items = self.events.setdefault(task_id, [])
        sequence = len(items) + 1
        items.append(
            {
                "id": f"event_{uuid4().hex[:12]}",
                "task_id": task_id,
                "sequence": sequence,
                "event_type": event_type,
                "data_json": data,
                "created_at": datetime.now(UTC).isoformat(),
            }
        )
        return sequence

    def list_events(self, task_id: str, after_sequence: int = 0) -> list[dict[str, Any]]:
        return [item for item in self.events.get(task_id, []) if item["sequence"] > after_sequence]


class WorkflowTaskEventBridge:
    """Publishes workflow event names through the existing TaskEvent contract."""

    def __init__(
        self,
        record_event: Callable[[str, str, dict[str, Any]], int],
        list_events: Callable[[str, int], list[dict[str, Any]]],
    ) -> None:
        self.record_event = record_event
        self.list_events = list_events

    def emit(self, task_id: str, event: ExecutionEvent) -> int:
        sequence = self.record_event(task_id, event.event_type, event.data)
        event.sequence = sequence
        return sequence

    def publish_all(self, task_id: str, events: list[ExecutionEvent]) -> list[ExecutionEvent]:
        for event in events:
            self.emit(task_id, event)
        return events

    def reconnect(self, task_id: str, after_sequence: int = 0) -> list[dict[str, Any]]:
        return self.list_events(task_id, after_sequence)
