from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import (
    Confirmation,
    Task,
    TaskEvent,
    WorkflowEvent,
    WorkflowNodeRun,
    WorkflowRun,
)
from app.db.session import build_engine

WORKFLOW_ACTIVE = {"pending", "queued", "running", "retrying"}
TASK_ACTIVE = {"pending", "planning", "queued", "running", "retrying"}


@dataclass
class ReconcileSummary:
    checked_at: str
    dry_run: bool
    workflow_active: int = 0
    workflow_expired: int = 0
    workflow_recovered: int = 0
    node_expired: int = 0
    task_active: int = 0
    task_expired: int = 0
    confirmation_expired: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RunReconciler:
    """Detect and terminalize durable runs whose worker lease has expired.

    An expired run is not automatically replayed: GIS tools may have external
    side effects and old rows do not carry enough idempotency evidence. The
    original snapshot and artifacts remain intact and the recovery reason is
    persisted, allowing an operator to make an explicit retry.
    """

    def __init__(
        self,
        database_url: str | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = sessionmaker(
            bind=build_engine(database_url or self.settings.database_url, settings=self.settings),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def snapshot(self) -> dict[str, Any]:
        now = datetime.now(UTC)
        with self.session_factory() as session:
            workflow_rows = session.scalars(
                select(WorkflowRun).where(WorkflowRun.status.in_(WORKFLOW_ACTIVE))
            ).all()
            task_rows = session.scalars(select(Task).where(Task.status.in_(TASK_ACTIVE))).all()
            waiting = session.scalar(
                select(Confirmation.id).where(
                    Confirmation.status == "pending",
                    Confirmation.expires_at.is_not(None),
                    Confirmation.expires_at <= now,
                ).limit(1)
            )
            return {
                "checked_at": now.isoformat(),
                "lease_seconds": self.settings.run_lease_seconds,
                "workflow_active": len(workflow_rows),
                "workflow_expired": sum(self._workflow_expired(row, now) for row in workflow_rows),
                "task_active": len(task_rows),
                "task_expired": sum(self._task_expired(row, now) for row in task_rows),
                "expired_confirmation_present": waiting is not None,
            }

    def reconcile(self, *, dry_run: bool = True) -> dict[str, Any]:
        now = datetime.now(UTC)
        summary = ReconcileSummary(checked_at=now.isoformat(), dry_run=dry_run)
        workflow_events: list[tuple[str, str | None]] = []
        task_events: list[str] = []
        with self.session_factory() as session:
            workflows = session.scalars(
                select(WorkflowRun)
                .where(WorkflowRun.status.in_(WORKFLOW_ACTIVE))
                .with_for_update(skip_locked=True)
            ).all()
            summary.workflow_active = len(workflows)
            for run in workflows:
                if not self._workflow_expired(
                    run, now, default_timeout_seconds=self.settings.workflow_run_timeout_seconds
                ):
                    continue
                summary.workflow_expired += 1
                if dry_run:
                    continue
                reason = "worker lease expired" if run.lease_expires_at else "legacy run timed out"
                run.status = "timed_out"
                run.completed_at = now
                run.last_transition_at = now
                run.terminal_reason = reason
                run.recovery_reason = reason
                run.recovery_count = (run.recovery_count or 0) + 1
                run.error_code = "RUN_LEASE_EXPIRED"
                run.error_message = reason
                nodes = session.scalars(
                    select(WorkflowNodeRun).where(
                        WorkflowNodeRun.workflow_run_id == run.id,
                        WorkflowNodeRun.status.in_(WORKFLOW_ACTIVE),
                    )
                ).all()
                for node in nodes:
                    node.status = "timed_out"
                    node.completed_at = now
                    node.last_transition_at = now
                    node.terminal_reason = reason
                    node.recovery_reason = reason
                    node.recovery_count = (node.recovery_count or 0) + 1
                    node.error_code = "NODE_LEASE_EXPIRED"
                    node.error_message = reason
                    summary.node_expired += 1
                workflow_events.append((run.id, run.task_id))
                summary.workflow_recovered += 1

            tasks = session.scalars(
                select(Task).where(Task.status.in_(TASK_ACTIVE)).with_for_update(skip_locked=True)
            ).all()
            summary.task_active = len(tasks)
            for task in tasks:
                if not self._task_expired(
                    task, now, default_timeout_seconds=self.settings.task_run_timeout_seconds
                ):
                    continue
                summary.task_expired += 1
                if dry_run:
                    continue
                reason = (
                    "worker lease expired" if task.lease_expires_at else "legacy task timed out"
                )
                task.status = "timed_out"
                task.completed_at = now
                task.updated_at = now
                task.last_transition_at = now
                task.terminal_reason = reason
                task.recovery_reason = reason
                task.recovery_count = (task.recovery_count or 0) + 1
                task.error_code = "TASK_LEASE_EXPIRED"
                task.error_message = reason
                task_events.append(task.id)

            confirmations = session.scalars(
                select(Confirmation).where(
                    Confirmation.status == "pending",
                    Confirmation.expires_at.is_not(None),
                    Confirmation.expires_at <= now,
                )
            ).all()
            summary.confirmation_expired = len(confirmations)
            if not dry_run:
                for confirmation in confirmations:
                    confirmation.status = "expired"
                    confirmation.decision = "expire"
                    confirmation.resolved_at = now
                    task = session.get(Task, confirmation.task_id)
                    if task and task.status == "waiting_user":
                        task.status = "timed_out"
                        task.completed_at = now
                        task.updated_at = now
                        task.last_transition_at = now
                        task.terminal_reason = "confirmation expired"
                        task.error_code = "CONFIRMATION_EXPIRED"
                        task.error_message = "confirmation expired"
                        task_events.append(task.id)
                self._append_events(session, workflow_events, task_events, now)
                session.commit()
        return summary.to_dict()

    @staticmethod
    def _workflow_expired(
        run: WorkflowRun,
        now: datetime,
        *,
        default_timeout_seconds: int | None = None,
    ) -> bool:
        if run.lease_expires_at:
            return run.lease_expires_at <= now
        base = run.heartbeat_at or run.started_at or run.created_at
        timeout = max(
            60,
            run.timeout_seconds
            or default_timeout_seconds
            or get_settings().workflow_run_timeout_seconds,
        )
        return base <= now - timedelta(seconds=timeout)

    @staticmethod
    def _task_expired(
        task: Task,
        now: datetime,
        *,
        default_timeout_seconds: int | None = None,
    ) -> bool:
        if task.lease_expires_at:
            return task.lease_expires_at <= now
        base = task.heartbeat_at or task.started_at or task.updated_at or task.created_at
        timeout = max(
            60,
            task.timeout_seconds
            or default_timeout_seconds
            or get_settings().task_run_timeout_seconds,
        )
        return base <= now - timedelta(seconds=timeout)

    @staticmethod
    def _append_events(
        session: Any,
        workflow_events: list[tuple[str, str | None]],
        task_events: list[str],
        now: datetime,
    ) -> None:
        for run_id, task_id in workflow_events:
            sequence = session.scalar(
                select(func.max(WorkflowEvent.sequence)).where(
                    WorkflowEvent.workflow_run_id == run_id
                )
            ) or 0
            session.add(WorkflowEvent(
                id=f"workflow_event_{uuid4().hex[:16]}", workflow_run_id=run_id,
                task_id=task_id, sequence=sequence + 1, event_type="workflow.timed_out",
                data_json={"reason": "lease_expired", "reconciled": True}, created_at=now,
            ))
        for task_id in dict.fromkeys(task_events):
            sequence = session.scalar(
                select(func.max(TaskEvent.sequence)).where(TaskEvent.task_id == task_id)
            ) or 0
            session.add(TaskEvent(
                id=f"event_{uuid4().hex[:12]}", task_id=task_id, sequence=sequence + 1,
                event_type="task.timed_out",
                data_json={"reason": "lease_expired", "reconciled": True},
                created_at=now,
            ))
