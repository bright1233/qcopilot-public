from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import MCPEvent
from app.mcp.registry import _session_factory
from app.mcp.security import redact


def record_audit(
    *,
    server_id: str | None,
    event_type: str,
    actor_id: str | None = None,
    tool_id: str | None = None,
    task_id: str | None = None,
    data: dict[str, Any] | None = None,
    database_url: str | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> None:
    """Persist redacted MCP lifecycle audit without storing secret material."""

    factory = session_factory or _session_factory(database_url)
    with factory() as db:
        current = db.scalar(
            select(func.max(MCPEvent.sequence)).where(
                MCPEvent.server_id == server_id,
                MCPEvent.execution_id.is_(None),
            )
        )
        payload = {**(data or {})}
        if actor_id:
            payload["actor_id"] = actor_id
        db.add(
            MCPEvent(
                id=f"mcp_event_{uuid4().hex[:24]}",
                server_id=server_id,
                mcp_tool_id=tool_id,
                task_id=task_id,
                sequence=int(current or 0) + 1,
                event_type=event_type,
                data_json=redact(payload),
                created_at=datetime.now(UTC),
            )
        )
        db.commit()
