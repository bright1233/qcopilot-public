"""Transport helpers for resumable, project-scoped event streams."""

from __future__ import annotations

from fastapi import Request


def resolve_event_cursor(request: Request, after_sequence: int = 0) -> int:
    """Prefer an explicit query cursor, otherwise honor ``Last-Event-ID``."""

    if after_sequence > 0:
        return after_sequence
    raw = request.headers.get("last-event-id", "").strip()
    if not raw:
        return 0
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


__all__ = ["resolve_event_cursor"]
