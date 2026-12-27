"""Mission Event replay and Server-Sent Events framing."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime

from app.mission.runtime import MissionRepository


def sse_frame(event: dict[str, object]) -> str:
    return (
        f"id: {event['sequence']}\n"
        f"event: {event['event_type']}\n"
        f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
    )


async def stream_mission_events(
    repository: MissionRepository,
    run_id: str,
    *,
    after_sequence: int = 0,
    poll_interval: float = 0.25,
    heartbeat_seconds: float = 15.0,
    max_wait_seconds: float | None = None,
    terminal: Callable[[], bool] | None = None,
) -> AsyncIterator[str]:
    cursor = after_sequence
    started = asyncio.get_running_loop().time()
    last_activity = started
    while True:
        events = repository.list_events(run_id, cursor)
        for event in events:
            cursor = max(cursor, int(event["sequence"]))
            last_activity = asyncio.get_running_loop().time()
            yield sse_frame(event)
        now = asyncio.get_running_loop().time()
        if terminal is not None and terminal():
            return
        if max_wait_seconds is not None and now - started >= max_wait_seconds:
            return
        if now - last_activity >= heartbeat_seconds:
            heartbeat = {
                "sequence": cursor,
                "event_type": "mission.heartbeat",
                "mission_run_id": run_id,
                "data": {"after_sequence": cursor},
                "created_at": datetime.now(UTC).isoformat(),
            }
            last_activity = now
            yield sse_frame(heartbeat)
        await asyncio.sleep(poll_interval)
