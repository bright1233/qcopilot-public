"""Durable ReportEvent storage and SSE framing."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import ReportEvent
from app.db.session import build_engine


class ReportEventSink(Protocol):
    def record(
        self,
        report_run_id: str,
        event_type: str,
        data: dict[str, Any],
        task_id: str | None = None,
    ) -> int: ...


class PostgresReportEventRepository:
    """PostgreSQL-backed ordered event log for report runs."""

    def __init__(
        self,
        database_url: str | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        engine = build_engine(database_url or self.settings.database_url, settings=self.settings)
        self.session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def check_connection(self) -> None:
        with self.session_factory() as session:
            session.execute(text("select 1"))

    def record(
        self,
        report_run_id: str,
        event_type: str,
        data: dict[str, Any],
        task_id: str | None = None,
    ) -> int:
        with self.session_factory() as session:
            # ``max(sequence) + 1`` is not safe when the backend and a Celery
            # worker emit events at the same time.  Serialize writers for one
            # report run inside the PostgreSQL transaction, while keeping
            # independent report runs concurrent.
            session.execute(
                text("select pg_advisory_xact_lock(hashtext(:report_run_id))"),
                {"report_run_id": report_run_id},
            )
            sequence = (
                session.scalar(
                    select(func.max(ReportEvent.sequence)).where(
                        ReportEvent.report_run_id == report_run_id
                    )
                )
                or 0
            ) + 1
            session.add(
                ReportEvent(
                    id=f"report_event_{uuid4().hex[:16]}",
                    report_run_id=report_run_id,
                    task_id=task_id,
                    sequence=sequence,
                    event_type=event_type,
                    data_json=data,
                    created_at=datetime.now(UTC),
                )
            )
            session.commit()
            return sequence

    def list_events(self, report_run_id: str, after_sequence: int = 0) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(ReportEvent)
                .where(
                    ReportEvent.report_run_id == report_run_id,
                    ReportEvent.sequence > after_sequence,
                )
                .order_by(ReportEvent.sequence)
            ).all()
            return [
                {
                    "id": row.id,
                    "report_run_id": row.report_run_id,
                    "task_id": row.task_id,
                    "sequence": row.sequence,
                    "event_type": row.event_type,
                    "data_json": row.data_json,
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            ]


def _sse_frame(event: dict[str, Any]) -> str:
    return (
        f"id: {event['sequence']}\n"
        f"event: {event['event_type']}\n"
        f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
    )


async def stream_report_events(
    repository: PostgresReportEventRepository,
    report_run_id: str,
    *,
    after_sequence: int = 0,
    poll_interval: float = 0.25,
    heartbeat_seconds: float = 15.0,
    max_wait_seconds: float | None = None,
    terminal: Callable[[], bool] | None = None,
) -> AsyncIterator[str]:
    """Replay persisted events, then poll for new events until terminal state."""

    cursor = after_sequence
    started = asyncio.get_running_loop().time()
    last_activity = started
    while True:
        events = repository.list_events(report_run_id, cursor)
        for event in events:
            cursor = max(cursor, int(event["sequence"]))
            last_activity = asyncio.get_running_loop().time()
            yield _sse_frame(event)
        now = asyncio.get_running_loop().time()
        if terminal is not None and terminal():
            return
        if max_wait_seconds is not None and now - started >= max_wait_seconds:
            return
        if now - last_activity >= heartbeat_seconds:
            heartbeat = {
                "sequence": cursor,
                "event_type": "report.heartbeat",
                "report_run_id": report_run_id,
                "data_json": {"after_sequence": cursor},
                "created_at": datetime.now(UTC).isoformat(),
            }
            last_activity = now
            yield _sse_frame(heartbeat)
        await asyncio.sleep(poll_interval)
