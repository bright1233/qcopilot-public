from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import OutboxMessage
from app.platform.outbox.dispatcher import OutboxDispatcher
from app.platform.outbox.repository import OutboxMessageInput, OutboxRepository
from app.workflow.worker import CeleryWorkflowExecutor


class FakeJobClient:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict] = []

    def send_task(self, task_name: str, **kwargs) -> str:
        if self.fail:
            raise RuntimeError("broker unavailable")
        self.calls.append({"task_name": task_name, **kwargs})
        return "celery-task-1"


def _session_factory():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    OutboxMessage.__table__.create(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _message() -> OutboxMessageInput:
    return OutboxMessageInput(
        aggregate_type="workflow_run",
        aggregate_id="run-1",
        topic="qcopilot.workflow.execute",
        queue="gis.default",
        payload={"args": ["run-1"], "kwargs": {"project_id": "project-1"}},
        idempotency_key="workflow-run-1",
        available_at=datetime.now(UTC),
    )


def test_outbox_dispatches_and_records_task_id() -> None:
    factory = _session_factory()
    repository = OutboxRepository()
    with factory() as session:
        repository.enqueue(session, _message())
        session.commit()

    client = FakeJobClient()
    assert OutboxDispatcher(factory, client, repository).dispatch_once() == 1

    with factory() as session:
        rows = list(session.query(OutboxMessage))
        assert len(rows) == 1
        assert rows[0].status == "delivered"
        assert rows[0].payload_json["task_id"] == "celery-task-1"
    assert client.calls[0]["task_name"] == "qcopilot.workflow.execute"


def test_outbox_marks_retry_when_broker_fails() -> None:
    factory = _session_factory()
    repository = OutboxRepository()
    with factory() as session:
        repository.enqueue(session, _message())
        session.commit()

    assert OutboxDispatcher(factory, FakeJobClient(fail=True), repository).dispatch_once() == 0
    with factory() as session:
        row = session.query(OutboxMessage).one()
        assert row.status == "retry"
        assert row.attempts == 1
        assert "broker unavailable" in (row.last_error or "")


def test_outbox_enqueue_is_idempotent_and_rejects_conflicts() -> None:
    factory = _session_factory()
    repository = OutboxRepository()
    with factory() as session:
        first = repository.enqueue(session, _message())
        second = repository.enqueue(session, _message())
        assert first.id == second.id
        session.commit()

    conflicting = OutboxMessageInput(
        **{
            **_message().__dict__,
            "payload": {"args": ["different"], "kwargs": {}},
        }
    )
    with factory() as session, pytest.raises(ValueError, match="different message"):
        repository.enqueue(session, conflicting)


def test_outbox_reuses_row_after_unique_conflict_during_flush() -> None:
    factory = _session_factory()
    repository = OutboxRepository()
    with factory() as session:
        original = repository.enqueue(session, _message())
        session.commit()

    with factory() as session:
        real_scalar = session.scalar
        first_lookup = True

        def hide_existing(statement):
            nonlocal first_lookup
            if first_lookup:
                first_lookup = False
                return None
            return real_scalar(statement)

        session.scalar = hide_existing
        reused = repository.enqueue(session, _message())
        session.commit()

    assert reused.id == original.id


def test_outbox_conflict_preserves_outer_transaction_changes() -> None:
    factory = _session_factory()
    repository = OutboxRepository()
    with factory() as session:
        original = repository.enqueue(session, _message())
        session.commit()

    marker = OutboxMessageInput(
        aggregate_type="workflow_run",
        aggregate_id="run-marker",
        topic="qcopilot.workflow.execute",
        queue="gis.default",
        payload={"args": ["marker"], "kwargs": {}},
        idempotency_key="workflow-run-marker",
        available_at=datetime.now(UTC),
    )
    with factory() as session:
        real_scalar = session.scalar
        first_lookup = True

        def hide_existing(statement):
            nonlocal first_lookup
            if first_lookup:
                first_lookup = False
                return None
            return real_scalar(statement)

        # This pending outer-transaction change must survive the speculative
        # conflicting insert and the savepoint rollback.
        session.add(
            OutboxMessage(
                id="outbox_marker",
                aggregate_type=marker.aggregate_type,
                aggregate_id=marker.aggregate_id,
                topic=marker.topic,
                queue=marker.queue,
                payload_json=marker.payload,
                idempotency_key=marker.idempotency_key,
                status="pending",
                attempts=0,
                available_at=marker.available_at,
                created_at=marker.available_at,
                updated_at=marker.available_at,
            )
        )
        session.scalar = hide_existing
        reused = repository.enqueue(session, _message())
        session.commit()

    assert reused.id == original.id
    with factory() as session:
        assert session.get(OutboxMessage, "outbox_marker") is not None


def test_outbox_reclaims_stale_dispatching_rows() -> None:
    factory = _session_factory()
    repository = OutboxRepository()
    with factory() as session:
        row = repository.enqueue(session, _message())
        row.status = "dispatching"
        row.updated_at = datetime.now(UTC) - timedelta(minutes=10)
        session.commit()

    with factory() as session:
        rows = repository.claim(session, lease_seconds=60)
        assert len(rows) == 1
        assert rows[0].status == "dispatching"
        assert rows[0].attempts == 1


def test_workflow_executor_can_enqueue_durable_job_without_broker() -> None:
    factory = _session_factory()
    executor = CeleryWorkflowExecutor(
        outbox_enabled=True,
        outbox_session_factory=factory,
    )
    task_id = executor.enqueue_workflow(
        workflow_run_id="run-1",
        workflow={"workflow_id": "wf-1"},
        project_id="project-1",
        layers=[],
        input_values={},
    )
    with factory() as session:
        row = session.get(OutboxMessage, task_id)
        assert row is not None
        assert row.topic == "qcopilot.workflow.execute"
        assert row.status == "pending"
