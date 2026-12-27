from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.db.models import (
    Mission,
    MissionAuditEvent,
    MissionDelegation,
    MissionEvent,
    MissionRun,
    MissionStep,
    MissionStepRun,
)
from app.mission.plan import MissionPlan
from app.platform.outbox import OutboxMessageInput, OutboxRepository


def _now() -> datetime:
    return datetime.now(UTC)


def _redact_audit(value: Any, *, key: str = "") -> Any:
    lowered = key.lower()
    if any(
        marker in lowered
        for marker in ("token", "secret", "password", "authorization", "api_key")
    ):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {
            str(item_key): _redact_audit(item, key=str(item_key))
            for item_key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_audit(item) for item in value]
    return value


class MissionRepository:
    """PostgreSQL-backed Mission source of truth; SQLite is test-only."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.engine = create_engine(database_url, pool_pre_ping=True)
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False
        )
        self.outbox_repository = OutboxRepository()

    def check_connection(self) -> None:
        with self.session_factory() as session:
            session.execute(text("select 1"))

    def create_mission(
        self,
        plan: MissionPlan,
        *,
        mission_id: str,
        title: str | None = None,
        owner_user_id: str | None = None,
        organization_id: str | None = None,
    ) -> None:
        now = _now()
        with self.session_factory() as session:
            if session.get(Mission, mission_id) is not None:
                return
            session.add(
                Mission(
                    id=mission_id,
                    project_id=plan.project_id,
                    organization_id=organization_id,
                    owner_user_id=owner_user_id,
                    title=title or plan.mission_goal[:255],
                    goal=plan.mission_goal,
                    mission_type="mission",
                    status="draft",
                    current_version=plan.plan_version,
                    # Keep only structured, bounded plan metadata.  The
                    # Copilot adapter uses this to project a terminal Mission
                    # result back to the originating task without copying the
                    # full Mission history into the Agent graph.
                    metadata_json={**dict(plan.metadata), "budget": plan.budget},
                    created_at=now,
                    updated_at=now,
                )
            )
            for index, step in enumerate(plan.steps):
                session.add(
                    MissionStep(
                        id=f"{mission_id}_step_{step.step_id}",
                        mission_id=mission_id,
                        step_key=step.step_id,
                        step_type=step.step_type,
                        agent_id=step.agent_id,
                        goal=step.goal,
                        order_index=index,
                        dependencies_json=step.dependencies,
                        allowed_tools_json=step.allowed_tools,
                        input_refs_json=step.input_refs,
                        output_contract_json=step.output_contract,
                        evidence_policy_json=step.evidence_policy,
                        budget_json=step.budget,
                        confirmation_policy_json=step.confirmation_policy,
                        condition_json=step.condition,
                        optional=step.optional,
                        created_at=now,
                    )
                )
            session.commit()

    def create_run(
        self,
        mission_id: str,
        *,
        run_id: str,
        conversation_id: str | None = None,
        task_id: str | None = None,
    ) -> None:
        now = _now()
        with self.session_factory() as session:
            mission = session.get(Mission, mission_id)
            if mission is None:
                raise KeyError(f"mission not found: {mission_id}")
            if session.get(MissionRun, run_id) is not None:
                return
            run = MissionRun(
                id=run_id,
                mission_id=mission_id,
                conversation_id=conversation_id,
                task_id=task_id,
                status="running",
                plan_version=mission.current_version,
                started_at=now,
                created_at=now,
                updated_at=now,
            )
            mission.status = "running"
            mission.updated_at = now
            session.add(run)
            steps = session.scalars(
                select(MissionStep)
                .where(MissionStep.mission_id == mission_id)
                .order_by(MissionStep.order_index)
            ).all()
            for step in steps:
                session.add(
                    MissionStepRun(
                        id=f"{run_id}_step_{step.step_key}",
                        mission_run_id=run_id,
                        step_id=step.id,
                        status="pending",
                        attempt=1,
                        plan_version=mission.current_version,
                        created_at=now,
                        updated_at=now,
                    )
                )
            session.commit()
        self.record_event(run_id, "mission.created", {"mission_id": mission_id})

    def get_run_snapshot(self, run_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                return None
            mission = session.get(Mission, run.mission_id)
            steps = session.scalars(
                select(MissionStep).where(MissionStep.mission_id == run.mission_id)
            ).all()
            step_runs = session.scalars(
                select(MissionStepRun).where(MissionStepRun.mission_run_id == run_id)
            ).all()
            step_by_id = {step.id: step for step in steps}
            return {
                "mission": {
                    "id": mission.id if mission else None,
                    "project_id": mission.project_id if mission else None,
                    "goal": mission.goal if mission else None,
                    "status": mission.status if mission else None,
                    "metadata": mission.metadata_json if mission else {},
                },
                "run": {
                    "id": run.id,
                    "mission_id": run.mission_id,
                    "status": run.status,
                    "plan_version": run.plan_version,
                    "task_id": run.task_id,
                    "conversation_id": run.conversation_id,
                    "current_step_id": run.current_step_id,
                    "cancel_requested": run.cancel_requested,
                    "error_code": run.error_code,
                    "error_message": run.error_message,
                },
                "steps": {
                    step_by_id[item.step_id].step_key: {
                        "id": item.id,
                        "step_id": item.step_id,
                        "status": item.status,
                        "attempt": item.attempt,
                        "output": item.output_json,
                        "error_code": item.error_code,
                    }
                    for item in step_runs
                    if item.step_id in step_by_id
                },
            }

    def save_runtime_input(self, run_id: str, payload: dict[str, Any]) -> None:
        """Persist JSON-only resume input with credentials redacted."""

        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            run.runtime_input_json = _redact_audit(payload)
            run.updated_at = _now()
            session.commit()

    def enqueue_runtime(
        self,
        run_id: str,
        *,
        payload: dict[str, Any],
        queue: str,
        topic: str,
        idempotency_key: str,
        resume: bool = False,
    ) -> str:
        """Persist Mission input and its dispatch intent atomically.

        The returned outbox ID is also used as the Celery task ID by the
        dispatcher.  A process crash after this transaction commits therefore
        leaves a durable message that can be retried without losing the run.
        """

        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            now = _now()
            if resume:
                run.cancel_requested = False
                session.query(MissionStepRun).filter(
                    MissionStepRun.mission_run_id == run_id,
                    MissionStepRun.status.in_(
                        ["waiting_user", "waiting_dependency"]
                    ),
                ).update(
                    {
                        "status": "pending",
                        "error_code": None,
                        "error_message": None,
                        "updated_at": now,
                    }
                )
            run.runtime_input_json = _redact_audit(payload)
            run.status = "queued"
            run.error_code = None
            run.error_message = None
            run.task_id = None
            run.updated_at = now
            mission = session.get(Mission, run.mission_id)
            if mission is not None:
                mission.status = "queued"
                mission.updated_at = now
            outbox = self.outbox_repository.enqueue(
                session,
                OutboxMessageInput(
                    aggregate_type="mission_run",
                    aggregate_id=run_id,
                    topic=topic,
                    queue=queue,
                    payload={"kwargs": payload},
                    idempotency_key=idempotency_key,
                ),
            )
            run.task_id = outbox.id
            session.commit()
            return outbox.id

    def enqueue_retry_runtime(
        self,
        run_id: str,
        *,
        step_key: str | None,
        payload: dict[str, Any],
        queue: str,
        topic: str,
        idempotency_key: str,
    ) -> tuple[str, list[str]]:
        """Reset retryable steps and enqueue their task in one transaction."""

        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            if run.status in {"queued", "running", "paused"}:
                raise RuntimeError(f"mission run is already {run.status}")
            if run.status == "cancelled":
                raise RuntimeError("cancelled Mission runs cannot be retried")
            steps = session.scalars(
                select(MissionStepRun).where(MissionStepRun.mission_run_id == run_id)
            ).all()
            selected = [
                item
                for item in steps
                if item.status == "failed"
                and (step_key is None or item.step_id.endswith(f"_step_{step_key}"))
            ]
            if not selected:
                raise RuntimeError("no retryable failed Mission step")
            if any(item.error_code == "MISSION_UNKNOWN_OUTCOME" for item in selected):
                raise RuntimeError("Mission unknown outcome requires manual reconciliation")
            now = _now()
            reset_keys: list[str] = []
            for item in selected:
                item.status = "pending"
                item.attempt += 1
                item.delegation_id = None
                item.output_json = {}
                item.error_code = None
                item.error_message = None
                item.started_at = None
                item.completed_at = None
                item.updated_at = now
                reset_keys.append(item.step_id.rsplit("_step_", 1)[-1])
            run.status = "queued"
            run.task_id = None
            run.cancel_requested = False
            run.error_code = None
            run.error_message = None
            run.completed_at = None
            run.runtime_input_json = _redact_audit(payload)
            run.updated_at = now
            mission = session.get(Mission, run.mission_id)
            if mission is not None:
                mission.status = "queued"
                mission.updated_at = now
            outbox = self.outbox_repository.enqueue(
                session,
                OutboxMessageInput(
                    aggregate_type="mission_run",
                    aggregate_id=run_id,
                    topic=topic,
                    queue=queue,
                    payload={"kwargs": payload},
                    idempotency_key=idempotency_key,
                ),
            )
            run.task_id = outbox.id
            session.commit()
            return outbox.id, reset_keys

    def get_runtime_input(self, run_id: str) -> dict[str, Any]:
        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            return dict(run.runtime_input_json or {})

    def get_mission(self, mission_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            mission = session.get(Mission, mission_id)
            if mission is None:
                return None
            return {
                "id": mission.id,
                "project_id": mission.project_id,
                "organization_id": mission.organization_id,
                "owner_user_id": mission.owner_user_id,
                "title": mission.title,
                "goal": mission.goal,
                "mission_type": mission.mission_type,
                "status": mission.status,
                "current_version": mission.current_version,
                "metadata": mission.metadata_json,
                "created_at": mission.created_at.isoformat(),
                "updated_at": mission.updated_at.isoformat(),
            }

    def list_missions(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            statement = select(Mission).order_by(Mission.updated_at.desc())
            if project_id:
                statement = statement.where(Mission.project_id == project_id)
            items: list[dict[str, Any]] = []
            for mission in session.scalars(statement).all():
                latest_run = session.scalar(
                    select(MissionRun)
                    .where(MissionRun.mission_id == mission.id)
                    .order_by(MissionRun.updated_at.desc())
                    .limit(1)
                )
                items.append(
                    {
                        "id": mission.id,
                        "project_id": mission.project_id,
                        "title": mission.title,
                        "goal": mission.goal,
                        "status": mission.status,
                        "current_version": mission.current_version,
                        "created_at": mission.created_at.isoformat(),
                        "updated_at": mission.updated_at.isoformat(),
                        "latest_run": (
                            {
                                "id": latest_run.id,
                                "status": latest_run.status,
                                "task_id": latest_run.task_id,
                                "current_step_id": latest_run.current_step_id,
                                "updated_at": latest_run.updated_at.isoformat(),
                                "error_code": latest_run.error_code,
                            }
                            if latest_run
                            else None
                        ),
                    }
                )
            return items

    def get_step_definition(self, run_id: str, step_key: str) -> dict[str, Any]:
        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            step = session.scalar(
                select(MissionStep).where(
                    MissionStep.mission_id == run.mission_id,
                    MissionStep.step_key == step_key,
                )
            )
            if step is None:
                raise KeyError(f"mission step not found: {step_key}")
            step_run = session.scalar(
                select(MissionStepRun).where(
                    MissionStepRun.mission_run_id == run_id,
                    MissionStepRun.step_id == step.id,
                )
            )
            if step_run is None:
                raise KeyError(f"mission step run not found: {step_key}")
            return {
                "id": step.id,
                "step_key": step.step_key,
                "step_type": step.step_type,
                "agent_id": step.agent_id,
                "goal": step.goal,
                "dependencies": list(step.dependencies_json or []),
                "allowed_tools": list(step.allowed_tools_json or []),
                "input_refs": list(step.input_refs_json or []),
                "output_contract": dict(step.output_contract_json or {}),
                "evidence_policy": dict(step.evidence_policy_json or {}),
                "budget": dict(step.budget_json or {}),
                "confirmation_policy": dict(step.confirmation_policy_json or {}),
                "condition": step.condition_json,
                "step_run_id": step_run.id,
                "step_run_status": step_run.status,
                "attempt": step_run.attempt,
                "delegation_id": step_run.delegation_id,
            }

    def refresh_ready_steps(self, run_id: str) -> list[str]:
        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            if run.status in {"paused", "cancelled", "completed", "failed"} or run.cancel_requested:
                return []
            steps = session.scalars(
                select(MissionStep).where(MissionStep.mission_id == run.mission_id)
            ).all()
            step_runs = session.scalars(
                select(MissionStepRun).where(MissionStepRun.mission_run_id == run_id)
            ).all()
            by_key = {step.id: step for step in steps}
            by_key_status = {by_key[item.step_id].step_key: item.status for item in step_runs}
            ready: list[str] = []
            for item in step_runs:
                step = by_key.get(item.step_id)
                if step is None or item.status not in {"pending", "ready"}:
                    continue
                dependencies = list(step.dependencies_json or [])
                dependencies_completed = all(
                    by_key_status.get(dependency) in {"completed", "skipped"}
                    for dependency in dependencies
                )
                if dependencies_completed:
                    item.status = "ready"
                    item.updated_at = _now()
                    ready.append(step.step_key)
            session.commit()
            return ready

    def mark_step_running(self, run_id: str, step_key: str) -> None:
        with self.session_factory() as session:
            run, step_run = self._step_run(session, run_id, step_key)
            if run.status in {"paused", "cancelled"} or run.cancel_requested:
                raise RuntimeError("mission run is not dispatchable")
            if step_run.status not in {"pending", "ready"}:
                raise RuntimeError(f"step is not dispatchable: {step_key}")
            now = _now()
            step_run.status = "running"
            step_run.started_at = now
            step_run.updated_at = now
            run.current_step_id = step_run.step_id
            run.updated_at = now
            session.commit()

    def reset_interrupted_step(self, run_id: str, step_key: str) -> None:
        """Return an interrupted idempotent step to the durable ready path."""

        with self.session_factory() as session:
            _run, step_run = self._step_run(session, run_id, step_key)
            step_run.status = "pending"
            step_run.attempt += 1
            step_run.delegation_id = None
            step_run.error_code = "WORKER_RESTART_RECOVERED"
            step_run.error_message = "step returned to pending after Mission Worker restart"
            step_run.updated_at = _now()
            session.commit()

    def complete_step(self, run_id: str, step_key: str, output: dict[str, Any]) -> None:
        with self.session_factory() as session:
            run, step_run = self._step_run(session, run_id, step_key)
            now = _now()
            step_run.status = "completed"
            step_run.output_json = output
            step_run.completed_at = now
            step_run.updated_at = now
            run.current_step_id = None
            run.updated_at = now
            session.commit()

    def set_step_status(
        self,
        run_id: str,
        step_key: str,
        status: str,
        *,
        output: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> None:
        with self.session_factory() as session:
            run, step_run = self._step_run(session, run_id, step_key)
            now = _now()
            step_run.status = status
            step_run.output_json = output or step_run.output_json
            step_run.error_code = error_code
            step_run.error_message = error_message
            step_run.updated_at = now
            if status in {"completed", "failed", "cancelled", "skipped"}:
                step_run.completed_at = now
            if run.current_step_id == step_run.step_id and status != "running":
                run.current_step_id = None
            run.updated_at = now
            session.commit()

    def create_delegation(self, request: Any, *, step_run_id: str) -> str:
        with self.session_factory() as session:
            existing = session.get(MissionDelegation, request.delegation_id)
            if existing is not None:
                return existing.id
            now = _now()
            step_run = session.get(MissionStepRun, step_run_id)
            if step_run is None:
                raise KeyError(f"mission step run not found: {step_run_id}")
            step_run.delegation_id = request.delegation_id
            step_run.updated_at = now
            session.add(
                MissionDelegation(
                    id=request.delegation_id,
                    mission_run_id=request.mission_run_id,
                    step_run_id=step_run_id,
                    step_id=request.step_id,
                    agent_id=request.agent_id,
                    goal=request.goal,
                    input_refs_json=[item.model_dump(mode="json") for item in request.input_refs],
                    allowed_tool_ids_json=request.allowed_tool_ids,
                    expected_output_schema_json=request.expected_output_schema,
                    evidence_requirements_json=request.evidence_requirements,
                    artifact_requirements_json=request.artifact_requirements,
                    permission_snapshot_json=request.permission_snapshot,
                    budget_json=request.budget,
                    timeout_seconds=request.timeout_seconds,
                    retry_policy_json=request.retry_policy,
                    attempt=int(request.retry_policy.get("attempt", 1)),
                    status="running",
                    started_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
            session.commit()
            return request.delegation_id

    def complete_delegation(
        self,
        delegation_id: str,
        result: dict[str, Any],
        *,
        status: str,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> None:
        with self.session_factory() as session:
            row = session.get(MissionDelegation, delegation_id)
            if row is None:
                raise KeyError(f"mission delegation not found: {delegation_id}")
            row.status = status
            row.result_json = result
            row.error_code = error_code
            row.error_message = error_message
            row.completed_at = _now()
            row.updated_at = _now()
            session.commit()

    def get_delegation(self, delegation_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            row = session.get(MissionDelegation, delegation_id)
            if row is None:
                return None
            return {
                "id": row.id,
                "mission_run_id": row.mission_run_id,
                "step_run_id": row.step_run_id,
                "step_id": row.step_id,
                "agent_id": row.agent_id,
                "attempt": row.attempt,
                "status": row.status,
                "result": row.result_json,
                "error_code": row.error_code,
                "error_message": row.error_message,
            }

    def update_run_status(self, run_id: str, status: str, **changes: Any) -> None:
        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            run.status = status
            mission = session.get(Mission, run.mission_id)
            if mission is not None:
                mission.status = status
                mission.updated_at = _now()
            for key, value in changes.items():
                if hasattr(run, key):
                    setattr(run, key, value)
            run.updated_at = _now()
            if status in {"completed", "failed", "cancelled"}:
                run.completed_at = _now()
            session.commit()

    def pause_run(self, run_id: str) -> None:
        self.update_run_status(run_id, "paused")
        self.record_event(run_id, "mission.paused", {})

    def resume_run(self, run_id: str) -> None:
        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            run.status = "running"
            run.cancel_requested = False
            run.updated_at = _now()
            session.query(MissionStepRun).filter(
                MissionStepRun.mission_run_id == run_id,
                MissionStepRun.status.in_(["waiting_user", "waiting_dependency"]),
            ).update(
                {
                    "status": "pending",
                    "error_code": None,
                    "error_message": None,
                    "updated_at": _now(),
                }
            )
            session.commit()
        self.record_event(run_id, "mission.resumed", {})

    def retry_failed_steps(self, run_id: str, step_key: str | None = None) -> list[str]:
        """Reset failed steps for a deliberate, durable retry."""

        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            if run.status in {"queued", "running", "paused"}:
                raise RuntimeError(f"mission run is already {run.status}")
            if run.status == "cancelled":
                raise RuntimeError("cancelled Mission runs cannot be retried")
            steps = session.scalars(
                select(MissionStepRun).where(MissionStepRun.mission_run_id == run_id)
            ).all()
            selected = [
                item
                for item in steps
                if item.status == "failed"
                and (step_key is None or item.step_id.endswith(f"_step_{step_key}"))
            ]
            if not selected:
                raise RuntimeError("no retryable failed Mission step")
            if any(item.error_code == "MISSION_UNKNOWN_OUTCOME" for item in selected):
                raise RuntimeError("Mission unknown outcome requires manual reconciliation")
            now = _now()
            reset_keys: list[str] = []
            for item in selected:
                item.status = "pending"
                item.attempt += 1
                item.delegation_id = None
                item.output_json = {}
                item.error_code = None
                item.error_message = None
                item.started_at = None
                item.completed_at = None
                item.updated_at = now
                reset_keys.append(item.step_id.rsplit("_step_", 1)[-1])
            run.status = "running"
            run.task_id = None
            run.cancel_requested = False
            run.error_code = None
            run.error_message = None
            run.completed_at = None
            run.updated_at = now
            mission = session.get(Mission, run.mission_id)
            if mission is not None:
                mission.status = "running"
                mission.updated_at = now
            session.commit()
            return reset_keys

    def cancel_run(self, run_id: str) -> None:
        with self.session_factory() as session:
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            run.cancel_requested = True
            running_exists = session.scalar(
                select(func.count())
                .select_from(MissionStepRun)
                .where(
                    MissionStepRun.mission_run_id == run_id,
                    MissionStepRun.status == "running",
                )
            )
            if not running_exists:
                run.status = "cancelled"
                run.completed_at = _now()
            session.query(MissionStepRun).filter(
                MissionStepRun.mission_run_id == run_id,
                MissionStepRun.status.in_(
                    ["pending", "ready", "waiting_user", "waiting_dependency"]
                ),
            ).update({"status": "cancelled", "updated_at": _now()})
            run.updated_at = _now()
            session.commit()
        self.record_event(run_id, "mission.cancelled", {"child_cancellation_requested": True})

    def record_event(self, run_id: str, event_type: str, data: dict[str, Any]) -> int:
        with self.session_factory() as session:
            if self.database_url.startswith("postgresql"):
                session.execute(
                    text("select pg_advisory_xact_lock(hashtext(:mission_run_id))"),
                    {"mission_run_id": run_id},
                )
            run = session.get(MissionRun, run_id)
            if run is None:
                raise KeyError(f"mission run not found: {run_id}")
            enriched = dict(data)
            if run.task_id and "task_id" not in enriched:
                enriched["task_id"] = run.task_id
            if run.conversation_id and "conversation_id" not in enriched:
                enriched["conversation_id"] = run.conversation_id
            payload = _redact_audit(enriched)
            last = session.scalar(
                select(MissionEvent.sequence)
                .where(MissionEvent.mission_run_id == run_id)
                .order_by(MissionEvent.sequence.desc())
                .limit(1)
                .with_for_update()
            )
            sequence = (last or 0) + 1
            session.add(
                MissionEvent(
                    id=f"mission_event_{uuid4().hex[:24]}",
                    mission_run_id=run_id,
                    sequence=sequence,
                    event_type=event_type,
                    data_json=payload,
                    created_at=_now(),
                )
            )
            session.add(
                MissionAuditEvent(
                    id=f"mission_audit_{uuid4().hex[:24]}",
                    mission_run_id=run_id,
                    event_type=event_type,
                    actor_id=payload.get("actor_id") if isinstance(payload, dict) else None,
                    task_id=payload.get("task_id") if isinstance(payload, dict) else None,
                    conversation_id=run.conversation_id if run else None,
                    step_run_id=payload.get("step_run_id")
                    if isinstance(payload, dict)
                    else None,
                    delegation_id=payload.get("delegation_id")
                    if isinstance(payload, dict)
                    else None,
                    data_json=payload if isinstance(payload, dict) else {"value": payload},
                    created_at=_now(),
                )
            )
            session.commit()
            return sequence

    def list_events(self, run_id: str, after_sequence: int = 0) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(MissionEvent)
                .where(
                    MissionEvent.mission_run_id == run_id,
                    MissionEvent.sequence > after_sequence,
                )
                .order_by(MissionEvent.sequence)
            ).all()
            return [
                {
                    "id": row.id,
                    "sequence": row.sequence,
                    "event_type": row.event_type,
                    "data": row.data_json,
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            ]

    def list_audit_events(self, run_id: str, limit: int = 200) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(MissionAuditEvent)
                .where(MissionAuditEvent.mission_run_id == run_id)
                .order_by(MissionAuditEvent.created_at, MissionAuditEvent.id)
                .limit(limit)
            ).all()
            return [
                {
                    "id": row.id,
                    "mission_run_id": row.mission_run_id,
                    "event_type": row.event_type,
                    "actor_id": row.actor_id,
                    "task_id": row.task_id,
                    "conversation_id": row.conversation_id,
                    "step_run_id": row.step_run_id,
                    "delegation_id": row.delegation_id,
                    "data": row.data_json,
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            ]

    def _step_run(self, session, run_id: str, step_key: str):
        run = session.get(MissionRun, run_id)
        if run is None:
            raise KeyError(f"mission run not found: {run_id}")
        step = session.scalar(
            select(MissionStep).where(
                MissionStep.mission_id == run.mission_id,
                MissionStep.step_key == step_key,
            )
        )
        if step is None:
            raise KeyError(f"mission step not found: {step_key}")
        step_run = session.scalar(
            select(MissionStepRun).where(
                MissionStepRun.mission_run_id == run_id,
                MissionStepRun.step_id == step.id,
            )
        )
        if step_run is None:
            raise KeyError(f"mission step run not found: {step_key}")
        return run, step_run


class MissionScheduler:
    """Persistent DAG scheduler; specialized Agent execution is injected later."""

    def __init__(self, repository: MissionRepository) -> None:
        self.repository = repository

    def tick(
        self,
        run_id: str,
        *,
        dispatch: Callable[[str], None] | None = None,
    ) -> list[str]:
        ready = self.repository.refresh_ready_steps(run_id)
        for step_key in ready:
            self.repository.record_event(run_id, "mission.step.ready", {"step_id": step_key})
            if dispatch is not None:
                dispatch(step_key)
        return ready
