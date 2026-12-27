"""Persistence operations for the transactional outbox."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import OutboxMessage


@dataclass(frozen=True)
class OutboxMessageInput:
    aggregate_type: str
    aggregate_id: str
    topic: str
    queue: str
    payload: dict[str, Any]
    idempotency_key: str
    available_at: datetime | None = None


class OutboxRepository:
    """Keep outbox state in the caller's transaction."""

    def enqueue(self, session: Session, message: OutboxMessageInput) -> OutboxMessage:
        existing = session.scalar(
            select(OutboxMessage).where(
                OutboxMessage.idempotency_key == message.idempotency_key
            )
        )
        if existing is not None:
            if (
                existing.aggregate_type != message.aggregate_type
                or existing.aggregate_id != message.aggregate_id
                or existing.topic != message.topic
                or existing.queue != message.queue
                or existing.payload_json != message.payload
            ):
                raise ValueError(
                    "outbox idempotency key is already bound to a different message: "
                    f"{message.idempotency_key}"
                )
            return existing

        now = datetime.now(UTC)
        row = OutboxMessage(
            id=f"outbox_{uuid4().hex}",
            aggregate_type=message.aggregate_type,
            aggregate_id=message.aggregate_id,
            topic=message.topic,
            queue=message.queue,
            payload_json=message.payload,
            idempotency_key=message.idempotency_key,
            status="pending",
            attempts=0,
            available_at=message.available_at or now,
            created_at=now,
            updated_at=now,
        )
        try:
            # Use a savepoint for the speculative insert.  A concurrent
            # unique-key conflict must not roll back business changes already
            # made in the caller's outer transaction.  The flush still happens
            # before the outer commit, so the conflict is observed here and
            # the durable row created by the winning transaction can be reused.
            with session.begin_nested():
                session.add(row)
                session.flush()
        except IntegrityError:
            existing = session.scalar(
                select(OutboxMessage).where(
                    OutboxMessage.idempotency_key == message.idempotency_key
                )
            )
            if existing is None:
                raise
            if (
                existing.aggregate_type != message.aggregate_type
                or existing.aggregate_id != message.aggregate_id
                or existing.topic != message.topic
                or existing.queue != message.queue
                or existing.payload_json != message.payload
            ):
                raise ValueError(
                    "outbox idempotency key is already bound to a different message: "
                    f"{message.idempotency_key}"
                ) from None
            return existing
        return row

    def recover_stale(
        self, session: Session, *, lease_seconds: int = 300
    ) -> int:
        """Return rows left in dispatching after a crashed dispatcher to retry."""

        now = datetime.now(UTC)
        stale_before = now - timedelta(seconds=max(1, lease_seconds))
        rows = list(
            session.scalars(
                select(OutboxMessage).where(
                    OutboxMessage.status == "dispatching",
                    OutboxMessage.updated_at < stale_before,
                )
            )
        )
        for row in rows:
            row.status = "retry"
            row.available_at = now
            row.updated_at = now
            row.last_error = "dispatcher lease expired; message reclaimed"
        return len(rows)

    def claim(
        self,
        session: Session,
        *,
        limit: int = 50,
        lease_seconds: int = 300,
    ) -> list[OutboxMessage]:
        self.recover_stale(session, lease_seconds=lease_seconds)
        # Recovery sets ``available_at`` using its own current timestamp.  Take
        # the claim timestamp afterwards so a reclaimed row is eligible in
        # this same transaction instead of waiting for the next poll.
        now = datetime.now(UTC)
        rows = list(
            session.scalars(
                select(OutboxMessage)
                .where(
                    OutboxMessage.available_at <= now,
                    or_(
                        OutboxMessage.status == "pending",
                        OutboxMessage.status == "retry",
                    ),
                )
                .order_by(OutboxMessage.created_at, OutboxMessage.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        for row in rows:
            row.status = "dispatching"
            row.attempts += 1
            row.updated_at = now
        return rows

    def mark_delivered(self, session: Session, row: OutboxMessage) -> None:
        now = datetime.now(UTC)
        row.status = "delivered"
        row.delivered_at = now
        row.updated_at = now
        row.last_error = None

    def mark_retry(
        self,
        session: Session,
        row: OutboxMessage,
        error: str,
        *,
        delay_seconds: int = 10,
    ) -> None:
        now = datetime.now(UTC)
        row.status = "retry"
        row.available_at = now + timedelta(seconds=max(1, delay_seconds))
        row.updated_at = now
        row.last_error = error[:4000]
