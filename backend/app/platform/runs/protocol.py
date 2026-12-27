"""Stable projection shared by the task center, SSE and audit surfaces.

The protocol deliberately accepts mappings instead of importing domain models.
Each execution domain keeps its own state machine and adapts its persisted
snapshot to this read-only contract at its boundary.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel, Field


class RunSummary(BaseModel):
    id: str
    type: str
    project_id: str
    status: str
    progress: float = Field(default=0, ge=0, le=100)
    created_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    current_stage: str | None = None
    error: str | None = None
    event_cursor: int = 0
    artifact_refs: list[dict[str, Any]] = Field(default_factory=list)
    allowed_actions: list[str] = Field(default_factory=list)


class RunSummaryProvider(Protocol):
    def get_run_summary(self, run_id: str, *, project_id: str | None = None) -> RunSummary | None:
        """Return a project-scoped read projection or ``None``."""


def summary_from_mapping(
    run_type: str,
    source: dict[str, Any],
    *,
    project_id: str | None = None,
) -> RunSummary:
    """Normalize a domain snapshot's run payload without leaking ORM rows."""

    run = source.get("run") if isinstance(source.get("run"), dict) else source
    mission = source.get("mission") if isinstance(source.get("mission"), dict) else {}
    resolved_project = (
        project_id
        or run.get("project_id")
        or source.get("project_id")
        or mission.get("project_id")
    )
    if not resolved_project:
        raise ValueError("run summary requires project_id")
    status = str(run.get("status") or "unknown")
    return RunSummary(
        id=str(run.get("id") or run.get("run_id")),
        type=run_type,
        project_id=str(resolved_project),
        status=status,
        progress=float(run.get("progress") or 0),
        created_at=run.get("created_at"),
        started_at=run.get("started_at"),
        completed_at=run.get("completed_at"),
        current_stage=run.get("current_stage") or run.get("current_step_id"),
        error=run.get("error") or run.get("error_message"),
        event_cursor=int(run.get("event_cursor") or run.get("last_sequence") or 0),
        artifact_refs=_artifact_refs(source, run),
        allowed_actions=_allowed_actions(status),
    )


def _artifact_refs(source: dict[str, Any], run: dict[str, Any]) -> list[dict[str, Any]]:
    raw = run.get("artifact_refs") or run.get("output_artifacts_json")
    if raw is None:
        raw = source.get("artifacts") or source.get("output_artifacts")
    if isinstance(raw, dict):
        return [
            dict(value, key=key) if isinstance(value, dict) else {"key": key, "value": value}
            for key, value in raw.items()
        ]
    return [item for item in raw or [] if isinstance(item, dict)]


def _allowed_actions(status: str) -> list[str]:
    if status in {"completed", "cancelled", "failed"}:
        return ["retry"] if status == "failed" else []
    if status in {"queued", "running", "planning", "generating"}:
        return ["pause", "cancel"]
    if status in {"waiting_user", "paused", "paused_pending"}:
        return ["resume", "cancel"]
    return ["cancel"]


__all__ = ["RunSummary", "RunSummaryProvider", "summary_from_mapping"]
