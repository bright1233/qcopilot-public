from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import (
    AgentRun,
    AgentTrace,
    Confirmation,
    Conversation,
    LLMCallLog,
    Message,
    Task,
    TaskEvent,
    TaskStep,
    ToolCall,
    WorkflowPlan,
)
from app.memory.release import MemoryReleaseGate
from app.platform.outbox import OutboxMessageInput, OutboxRepository

MAX_TASK_EVENTS = 5_000


def _now() -> datetime:
    return datetime.now(UTC)


def _redact_trace(value: Any, *, key: str = "") -> Any:
    lowered = key.lower()
    if any(
        marker in lowered
        for marker in ("token", "secret", "password", "authorization", "api_key")
    ):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {
            str(item_key): _redact_trace(item, key=str(item_key))
            for item_key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_trace(item) for item in value[:100]]
    if isinstance(value, str) and len(value) > 4000:
        return value[:4000] + "…"
    return value


class PostgresRepository:
    """SQLAlchemy-backed task/conversation repository.

    The repository exposes the same small contract as MockRepository. Domain
    Mock data remains owned by MockRepository; this class only persists the
    agent state required by Stage 3.5.
    """

    def __init__(
        self,
        database_url: str | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.database_url = database_url or self.settings.database_url
        self.engine = create_engine(
            self.database_url,
            pool_pre_ping=True,
            connect_args={"connect_timeout": self.settings.database_connect_timeout},
        )
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    def _conversation(
        self,
        session: Session,
        conversation_id: str,
        project_id: str,
        mode: str,
        user_id: str | None = None,
    ):
        conversation = session.get(Conversation, conversation_id)
        if conversation is not None:
            if conversation.project_id != project_id:
                raise ValueError("conversation project does not match request project")
            if user_id is not None and conversation.user_id != user_id:
                raise ValueError("conversation does not belong to the current user")
            return conversation
        if conversation is None:
            now = _now()
            conversation = Conversation(
                id=conversation_id,
                project_id=project_id,
                user_id=user_id,
                title="新对话",
                mode=mode,
                status="active",
                created_at=now,
                updated_at=now,
                last_message_at=now,
            )
            session.add(conversation)
        return conversation

    @staticmethod
    def _task_dict(task: Task) -> dict[str, Any]:
        metadata = dict(task.metadata_json or {})
        return {
            "id": task.id,
            "project_id": task.project_id,
            "conversation_id": task.conversation_id,
            "user_id": task.user_id,
            "type": task.task_type,
            "status": task.status,
            "progress": task.progress,
            "message": metadata.get("message"),
            "user_message": metadata.get("user_message", ""),
            "started_at": task.started_at.isoformat() if task.started_at else None,
            "completed_at": task.completed_at.isoformat() if task.completed_at else None,
            "created_at": task.created_at.isoformat(),
            "updated_at": task.updated_at.isoformat(),
            "requires_confirmation": task.requires_confirmation,
            "confirmation_id": task.confirmation_id,
            "plan": metadata.get("plan"),
            "route": metadata.get("route"),
            "validation": metadata.get("validation"),
        }

    def create_task(
        self,
        project_id: str,
        task_type: str,
        message: str,
        status: str = "pending",
        conversation_id: str | None = None,
        user_message: str | None = None,
        user_id: str | None = None,
    ) -> dict:
        task_id = f"task_{uuid4().hex[:12]}"
        conversation_id = conversation_id or f"conv_{uuid4().hex[:12]}"
        now = _now()
        original_message = user_message or message
        with self.session_factory() as session:
            conversation = self._conversation(
                session, conversation_id, project_id, task_type, user_id=user_id
            )
            if conversation.title == "新对话":
                metadata = dict(conversation.metadata_json or {})
                metadata.setdefault("title_source", "initial")
                metadata.setdefault("title_status", "pending")
                conversation.metadata_json = metadata
            sequence = session.scalar(
                select(func.max(Message.sequence)).where(Message.conversation_id == conversation_id)
            ) or 0
            user_message_id = f"msg_{uuid4().hex[:12]}"
            task = Task(
                id=task_id,
                project_id=project_id,
                conversation_id=conversation_id,
                user_id=user_id,
                task_type=task_type,
                selected_mode=task_type,
                status=status,
                progress=0,
                created_at=now,
                started_at=now if status == "running" else None,
                updated_at=now,
                last_transition_at=now,
                timeout_seconds=self.settings.task_run_timeout_seconds,
                metadata_json={
                    "message": message,
                    "user_message": original_message,
                    "user_message_id": user_message_id,
                },
            )
            session.add(task)
            session.add(
                Message(
                    id=user_message_id,
                    conversation_id=conversation.id,
                    task_id=task_id,
                    role="user",
                    message_type="text",
                    content=original_message,
                    sequence=sequence + 1,
                    created_at=now,
                )
            )
            conversation.updated_at = now
            conversation.last_message_at = now
            session.commit()
            return self._task_dict(task)

    def list_tasks(self, user_id: str | None = None) -> list[dict]:
        with self.session_factory() as session:
            statement = select(Task).order_by(Task.created_at.desc())
            if user_id is not None:
                statement = statement.where(Task.user_id == user_id)
            tasks = session.scalars(statement).all()
            return [self._task_dict(task) for task in tasks]

    def list_tasks_for_conversation(
        self, conversation_id: str, user_id: str | None = None
    ) -> list[dict]:
        with self.session_factory() as session:
            statement = select(Task).where(Task.conversation_id == conversation_id).order_by(
                Task.created_at.desc()
            )
            if user_id is not None:
                statement = statement.where(Task.user_id == user_id)
            return [self._task_dict(task) for task in session.scalars(statement).all()]

    def get_task(self, task_id: str) -> dict | None:
        with self.session_factory() as session:
            task = session.get(Task, task_id)
            return self._task_dict(task) if task else None

    def update_task(self, task_id: str, **changes: Any) -> dict | None:
        with self.session_factory() as session:
            task = session.get(Task, task_id)
            if task is None:
                return None
            metadata = dict(task.metadata_json or {})
            for key in ("message", "user_message", "plan", "route", "validation", "agent_state"):
                if key in changes:
                    metadata[key] = changes.pop(key)
            if "route" in metadata and metadata["route"]:
                task.detected_intent = metadata["route"].get("intent")
            next_status = changes.get("status")
            if next_status and next_status != task.status:
                task.last_transition_at = _now()
            for key, value in changes.items():
                if key == "type":
                    key = "task_type"
                if hasattr(task, key):
                    setattr(task, key, value)
            task.metadata_json = metadata
            task.updated_at = _now()
            if task.status in {"pending", "routing", "planning", "running", "synthesizing"}:
                task.heartbeat_at = _now()
                task.lease_expires_at = _now() + timedelta(seconds=self.settings.run_lease_seconds)
            if (
                task.status in {"completed", "failed", "cancelled", "timed_out"}
                and task.completed_at is None
            ):
                task.completed_at = _now()
                task.lease_expires_at = None
            if metadata.get("plan"):
                self._save_plan(session, task, metadata["plan"], metadata.get("validation"))
            session.commit()
            return self._task_dict(task)

    def renew_task_lease(self, task_id: str) -> bool:
        """Renew only a live task, without rewriting its state or metadata."""

        now = _now()
        with self.session_factory() as session:
            task = session.scalar(
                select(Task).where(Task.id == task_id).with_for_update()
            )
            if (
                task is None
                or task.status not in {"pending", "routing", "planning", "running", "synthesizing"}
                or (task.lease_expires_at and task.lease_expires_at <= now)
            ):
                return False
            task.heartbeat_at = now
            task.lease_expires_at = now + timedelta(seconds=self.settings.run_lease_seconds)
            session.commit()
            return True

    def _save_plan(
        self,
        session: Session,
        task: Task,
        plan: dict[str, Any],
        validation: dict[str, Any] | None = None,
    ) -> None:
        now = _now()
        workflow_plan = session.scalar(
            select(WorkflowPlan).where(WorkflowPlan.task_id == task.id, WorkflowPlan.version == 1)
        )
        if workflow_plan is None:
            workflow_plan = WorkflowPlan(
                id=f"plan_{uuid4().hex[:12]}",
                task_id=task.id,
                version=1,
                created_at=now,
            )
            session.add(workflow_plan)
        workflow_plan.goal = plan.get("goal", "")
        workflow_plan.plan_json = plan
        workflow_plan.validated = bool(validation and validation.get("valid"))
        workflow_plan.validation_result_json = validation or {}
        workflow_plan.requires_confirmation = bool(plan.get("requires_confirmation"))
        workflow_plan.updated_at = now
        task.requires_confirmation = workflow_plan.requires_confirmation
        for index, step in enumerate(plan.get("steps", []), start=1):
            row = session.scalar(
                select(TaskStep).where(TaskStep.task_id == task.id, TaskStep.step_id == step["id"])
            )
            if row is None:
                row = TaskStep(
                    id=f"task_step_{uuid4().hex[:12]}", task_id=task.id, step_id=step["id"]
                )
                session.add(row)
            row.sequence = index
            row.task_type = step.get("action", "agent")
            row.tool_name = step.get("tool_name")
            row.description = step.get("description", "")
            row.status = "pending"
            row.depends_on_json = step.get("depends_on", [])
            row.input_json = step.get("inputs", {})
            row.risk_level = step.get("risk_level", "low")
            row.requires_confirmation = step.get("requires_confirmation", False)

    def cancel_task(self, task_id: str) -> dict | None:
        return self.update_task(task_id, status="cancelled", message="任务已停止")

    def record_event(self, task_id: str, event_type: str, data: dict[str, Any]) -> int:
        with self.session_factory() as session:
            sequence = (
                session.scalar(
                    select(func.max(TaskEvent.sequence)).where(TaskEvent.task_id == task_id)
                )
                or 0
            ) + 1
            session.add(
                TaskEvent(
                    id=f"event_{uuid4().hex[:12]}",
                    task_id=task_id,
                    sequence=sequence,
                    event_type=event_type,
                    data_json=data,
                    created_at=_now(),
                )
            )
            session.commit()
            return sequence

    def list_events(self, task_id: str, after_sequence: int = 0) -> list[dict]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(TaskEvent)
                .where(TaskEvent.task_id == task_id, TaskEvent.sequence > after_sequence)
                .order_by(TaskEvent.sequence)
                .limit(MAX_TASK_EVENTS)
            ).all()
            return [
                {
                    "id": row.id,
                    "task_id": row.task_id,
                    "sequence": row.sequence,
                    "event_type": row.event_type,
                    "data_json": row.data_json,
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            ]

    def save_agent_run(self, task_id: str, state: dict[str, Any], status: str) -> str:
        run_id = state.get("agent_run_id") or f"run_{uuid4().hex[:12]}"
        with self.session_factory() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise KeyError(f"Task not found: {task_id}")
            existing = session.get(AgentRun, run_id)
            if existing is None:
                existing = AgentRun(
                    id=run_id,
                    task_id=task_id,
                    conversation_id=state["conversation_id"],
                    thread_id=task_id,
                    started_at=_now(),
                )
                session.add(existing)
            existing.status = status
            existing.route_result_json = state.get("route", {})
            existing.plan_json = state.get("plan", {})
            existing.completed_at = (
                _now() if status in {"completed", "failed", "cancelled"} else None
            )
            metadata = dict(task.metadata_json or {})
            metadata["agent_run_id"] = run_id
            metadata["agent_state"] = dict(state)
            task.metadata_json = metadata
            task.updated_at = _now()
            self._enqueue_memory_extract(session, task, task_id, run_id, status, metadata)
            session.commit()
        return run_id

    def complete_task_with_message_and_outbox(
        self,
        task_id: str,
        state: dict[str, Any],
        status: str,
        final_message: dict[str, Any] | None,
    ) -> str:
        """Persist the terminal AgentRun, final message and extraction event together."""

        run_id = state.get("agent_run_id") or f"run_{uuid4().hex[:12]}"
        with self.session_factory() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise KeyError(f"Task not found: {task_id}")
            existing = session.get(AgentRun, run_id)
            if existing is None:
                existing = AgentRun(
                    id=run_id,
                    task_id=task_id,
                    conversation_id=state["conversation_id"],
                    thread_id=task_id,
                    started_at=_now(),
                )
                session.add(existing)
            existing.status = status
            existing.route_result_json = state.get("route", {})
            existing.plan_json = state.get("plan", {})
            existing.completed_at = (
                _now() if status in {"completed", "failed", "cancelled"} else None
            )
            metadata = dict(task.metadata_json or {})
            metadata["agent_run_id"] = run_id
            metadata["agent_state"] = dict(state)
            task.metadata_json = metadata
            if status in {"completed", "failed", "cancelled", "timed_out"}:
                task.status = status
                task.progress = 100 if status == "completed" else task.progress
                task.completed_at = task.completed_at or _now()
                task.last_transition_at = _now()
                task.lease_expires_at = None
            task.updated_at = _now()
            if final_message:
                source_event_id = str(final_message.get("source_event_id") or "")
                already = session.scalar(
                    select(Message).where(Message.source_event_id == source_event_id)
                ) if source_event_id else None
                if already is None:
                    next_sequence = int(
                        session.scalar(
                            select(func.coalesce(func.max(Message.sequence), 0)).where(
                                Message.conversation_id == task.conversation_id
                            )
                        )
                        or 0
                    ) + 1
                    session.add(
                        Message(
                            id=f"msg_{uuid4().hex}",
                            conversation_id=task.conversation_id,
                            task_id=task_id,
                            role="assistant",
                            message_type="text",
                            content=str(final_message.get("content") or ""),
                            payload_json=dict(final_message.get("data") or {}),
                            source_event_id=source_event_id or None,
                            sequence=next_sequence,
                            created_at=_now(),
                        )
                    )
            self._enqueue_memory_extract(session, task, task_id, run_id, status, metadata)
            session.commit()
        return run_id

    def _enqueue_memory_extract(
        self,
        session: Session,
        task: Task,
        task_id: str,
        run_id: str,
        status: str,
        metadata: dict[str, Any],
    ) -> None:
        if not (
            status == "completed"
            and MemoryReleaseGate(self.settings).candidate_enabled(task.project_id)
            and task.user_id
            and metadata.get("user_message_id")
        ):
            return
        OutboxRepository().enqueue(
            session,
            OutboxMessageInput(
                aggregate_type="task",
                aggregate_id=task_id,
                topic="qcopilot.memory.extract",
                queue=self.settings.celery_default_queue,
                payload={
                    "args": [],
                    "kwargs": {
                        "project_id": task.project_id,
                        "user_id": task.user_id,
                        "message_id": str(metadata["user_message_id"]),
                        "conversation_id": task.conversation_id,
                        "task_id": task_id,
                        "evidence_refs": [f"task:{task_id}"],
                    },
                },
                idempotency_key=f"memory-extract:{task_id}:{run_id}:rules-v1",
            ),
        )

    def load_agent_run(self, task_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            task = session.get(Task, task_id)
            if task is None:
                return None
            metadata = dict(task.metadata_json or {})
            snapshot = metadata.get("agent_state")
            if snapshot:
                return dict(snapshot)
            run = session.scalar(
                select(AgentRun)
                .where(AgentRun.task_id == task_id)
                .order_by(AgentRun.started_at.desc())
            )
            if run is None:
                return None
            return {
                "agent_run_id": run.id,
                "task_id": task.id,
                "conversation_id": task.conversation_id,
                "project_id": task.project_id,
                "requested_mode": task.selected_mode,
                "effective_mode": task.selected_mode,
                "user_message": metadata.get("user_message", ""),
                "route": run.route_result_json,
                "plan": run.plan_json,
                "validation": metadata.get("validation", {}),
                "step_results": {},
                "tool_results": [],
                "status": task.status,
                "progress": task.progress,
                "confirmed": False,
                "resume": True,
                "errors": [],
            }

    def request_confirmation(self, task_id: str, plan: dict[str, Any]) -> dict:
        with self.session_factory() as session:
            existing = session.scalar(
                select(Confirmation)
                .where(Confirmation.task_id == task_id, Confirmation.status == "pending")
                .order_by(Confirmation.requested_at.desc())
            )
            if existing:
                return self._confirmation_dict(existing)
            item = Confirmation(
                id=f"confirm_{uuid4().hex[:12]}",
                task_id=task_id,
                confirmation_type="plan",
                title="QCopilot 已生成工作流",
                description="请确认后继续执行 Mock 工作流。",
                payload_json=plan,
                requested_at=_now(),
                expires_at=_now() + timedelta(seconds=self.settings.confirmation_ttl_seconds),
            )
            session.add(item)
            task = session.get(Task, task_id)
            if task:
                task.confirmation_id = item.id
                task.requires_confirmation = True
                task.status = "waiting_user"
                task.updated_at = _now()
            session.commit()
            return self._confirmation_dict(item)

    @staticmethod
    def _confirmation_dict(item: Confirmation) -> dict:
        return {
            "id": item.id,
            "task_id": item.task_id,
            "status": item.status,
            "decision": item.decision,
            "comment": item.comment or "",
            "payload_json": item.payload_json,
            "requested_at": item.requested_at.isoformat(),
            "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
            "expires_at": item.expires_at.isoformat() if item.expires_at else None,
        }

    def resolve_confirmation(
        self, task_id: str, confirmation_id: str | None, decision: str, comment: str = ""
    ) -> dict | None:
        with self.session_factory() as session:
            item = session.get(Confirmation, confirmation_id) if confirmation_id else None
            if item is None:
                item = session.scalar(
                    select(Confirmation)
                    .where(Confirmation.task_id == task_id)
                    .order_by(Confirmation.requested_at.desc())
                )
            if item is None:
                return None
            if item.status == "pending":
                item.status = "approved" if decision == "approve" else "rejected"
                item.decision = decision
                item.comment = comment
                item.resolved_at = _now()
                task = session.get(Task, task_id)
                if task and decision != "approve":
                    task.status = "cancelled"
                    task.completed_at = _now()
                session.commit()
            return self._confirmation_dict(item)

    def log_llm_call(self, payload: dict[str, Any]) -> None:
        with self.session_factory() as session:
            session.add(LLMCallLog(id=f"llm_{uuid4().hex[:12]}", created_at=_now(), **payload))
            session.commit()

    def record_agent_trace(self, payload: dict[str, Any]) -> None:
        allowed = {
            "trace_id",
            "request_id",
            "session_id",
            "mission_id",
            "task_id",
            "project_id",
            "parent_trace_id",
            "agent_name",
            "event_type",
            "model_provider",
            "model_name",
            "input_token_count",
            "output_token_count",
            "latency_ms",
            "tool_calls_json",
            "retry_count",
            "status",
            "error_code",
            "cost_estimate",
        }
        values = {key: value for key, value in payload.items() if key in allowed}
        values.setdefault("id", f"trace_{uuid4().hex[:12]}")
        values["payload_json"] = _redact_trace(payload)
        values["tool_calls_json"] = _redact_trace(values.get("tool_calls_json", []))
        with self.session_factory() as session:
            session.add(AgentTrace(created_at=_now(), **values))
            session.commit()

    def list_agent_traces(
        self,
        *,
        project_id: str,
        task_id: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> list[dict[str, Any]]:
        filters = [AgentTrace.project_id == project_id]
        if task_id:
            filters.append(AgentTrace.task_id == task_id)
        with self.session_factory() as session:
            rows = session.scalars(
                select(AgentTrace)
                .where(*filters)
                .order_by(AgentTrace.created_at.desc(), AgentTrace.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            ).all()
            return [self._agent_trace_dict(row) for row in rows]

    @staticmethod
    def _agent_trace_dict(row: AgentTrace) -> dict[str, Any]:
        return {
            "id": row.id,
            "trace_id": row.trace_id,
            "request_id": row.request_id,
            "session_id": row.session_id,
            "mission_id": row.mission_id,
            "task_id": row.task_id,
            "project_id": row.project_id,
            "parent_trace_id": row.parent_trace_id,
            "agent_name": row.agent_name,
            "event_type": row.event_type,
            "model_provider": row.model_provider,
            "model_name": row.model_name,
            "input_token_count": row.input_token_count,
            "output_token_count": row.output_token_count,
            "latency_ms": row.latency_ms,
            "tool_calls": row.tool_calls_json or [],
            "retry_count": row.retry_count,
            "status": row.status,
            "error_code": row.error_code,
            "cost_estimate": row.cost_estimate,
            "payload": row.payload_json or {},
            "created_at": row.created_at.isoformat(),
        }

    def count_agent_traces(self, *, project_id: str, task_id: str | None = None) -> int:
        filters = [AgentTrace.project_id == project_id]
        if task_id:
            filters.append(AgentTrace.task_id == task_id)
        with self.session_factory() as session:
            return int(session.scalar(select(func.count(AgentTrace.id)).where(*filters)) or 0)

    def summarize_agent_traces(
        self, *, project_id: str, task_id: str | None = None
    ) -> dict[str, int]:
        filters = [AgentTrace.project_id == project_id]
        if task_id:
            filters.append(AgentTrace.task_id == task_id)
        with self.session_factory() as session:
            completed = int(
                session.scalar(
                    select(func.count(AgentTrace.id)).where(
                        *filters, AgentTrace.status == "completed"
                    )
                )
                or 0
            )
            failed = int(
                session.scalar(
                    select(func.count(AgentTrace.id)).where(*filters, AgentTrace.status == "failed")
                )
                or 0
            )
            retries = int(
                session.scalar(
                    select(func.coalesce(func.sum(AgentTrace.retry_count), 0)).where(*filters)
                )
                or 0
            )
            return {"completed": completed, "failed": failed, "retries": retries}

    def record_tool_call(self, payload: dict[str, Any]) -> None:
        with self.session_factory() as session:
            allowed = {
                "id",
                "task_id",
                "task_step_id",
                "agent_run_id",
                "tool_name",
                "tool_version",
                "risk_level",
                "side_effect_level",
                "idempotent",
                "input_json",
                "output_json",
                "status",
                "requires_confirmation",
                "started_at",
                "completed_at",
                "duration_ms",
                "error_code",
                "error_message",
            }
            values = {key: value for key, value in payload.items() if key in allowed}
            values.setdefault("id", f"tool_call_{uuid4().hex[:12]}")
            session.add(ToolCall(**values))
            session.commit()

    def list_messages(self, conversation_id: str) -> list[dict]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.sequence)
            ).all()
            return [
                {
                    "id": row.id,
                    "conversation_id": row.conversation_id,
                    "task_id": row.task_id,
                    "role": row.role,
                    "message_type": row.message_type,
                    "content": row.content,
                    "payload_json": row.payload_json,
                    "sequence": row.sequence,
                    "created_at": row.created_at.isoformat(),
                }
                for row in rows
            ]

    def add_message(
        self,
        conversation_id: str,
        task_id: str,
        role: str,
        message_type: str,
        content: str = "",
        payload: dict[str, Any] | None = None,
        source_event_id: str | None = None,
    ) -> dict:
        now = _now()
        with self.session_factory() as session:
            if source_event_id:
                existing = session.scalar(
                    select(Message).where(Message.source_event_id == source_event_id)
                )
                if existing is not None:
                    return {
                        "id": existing.id,
                        "conversation_id": existing.conversation_id,
                        "task_id": existing.task_id,
                        "role": existing.role,
                        "message_type": existing.message_type,
                        "content": existing.content,
                        "payload_json": existing.payload_json,
                        "sequence": existing.sequence,
                        "created_at": existing.created_at.isoformat(),
                    }
            if role == "assistant" and message_type == "error":
                existing = session.scalar(
                    select(Message)
                    .where(
                        Message.task_id == task_id,
                        Message.role == "assistant",
                        Message.message_type == "error",
                    )
                    .order_by(Message.sequence.desc())
                )
                if existing is not None:
                    return {
                        "id": existing.id,
                        "conversation_id": existing.conversation_id,
                        "task_id": existing.task_id,
                        "role": existing.role,
                        "message_type": existing.message_type,
                        "content": existing.content,
                        "payload_json": existing.payload_json,
                        "sequence": existing.sequence,
                        "created_at": existing.created_at.isoformat(),
                    }
            if role == "assistant" and message_type == "text":
                existing = session.scalar(
                    select(Message).where(
                        Message.task_id == task_id,
                        Message.role == "assistant",
                        Message.message_type == "text",
                    )
                )
                if existing is not None:
                    existing.content = content
                    existing.payload_json = payload or {}
                    existing.created_at = now
                    conversation = session.get(Conversation, conversation_id)
                    if conversation:
                        conversation.updated_at = now
                        conversation.last_message_at = now
                    session.commit()
                    return {
                        "id": existing.id,
                        "conversation_id": existing.conversation_id,
                        "task_id": existing.task_id,
                        "role": existing.role,
                        "message_type": existing.message_type,
                        "content": existing.content,
                        "payload_json": existing.payload_json,
                        "sequence": existing.sequence,
                        "created_at": existing.created_at.isoformat(),
                    }
            sequence = session.scalar(
                select(func.max(Message.sequence)).where(Message.conversation_id == conversation_id)
            ) or 0
            row = Message(
                id=f"msg_{uuid4().hex[:12]}",
                conversation_id=conversation_id,
                task_id=task_id,
                role=role,
                message_type=message_type,
                content=content,
                payload_json=payload or {},
                source_event_id=source_event_id,
                sequence=sequence + 1,
                created_at=now,
            )
            session.add(row)
            conversation = session.get(Conversation, conversation_id)
            if conversation:
                conversation.updated_at = now
                conversation.last_message_at = now
            session.commit()
            return {
                "id": row.id,
                "conversation_id": row.conversation_id,
                "task_id": row.task_id,
                "role": row.role,
                "message_type": row.message_type,
                "content": row.content,
                "payload_json": row.payload_json,
                "sequence": row.sequence,
                "created_at": row.created_at.isoformat(),
            }

    def claim_conversation_title(self, conversation_id: str) -> bool:
        """Atomically claim the one-time automatic title generation slot."""

        with self.session_factory() as session:
            row = session.get(Conversation, conversation_id)
            if row is None or row.title != "新对话":
                return False
            metadata = dict(row.metadata_json or {})
            if metadata.get("title_source") == "manual" or metadata.get(
                "title_status"
            ) == "generating":
                return False
            metadata["title_status"] = "generating"
            row.metadata_json = metadata
            session.commit()
            return True

    @staticmethod
    def _conversation_dict(row: Conversation, message_count: int = 0) -> dict[str, Any]:
        metadata = dict(row.metadata_json or {})
        return {
            "id": row.id,
            "project_id": row.project_id,
            "user_id": row.user_id,
            "visibility": metadata.get("visibility", "private"),
            "ownership_status": metadata.get(
                "ownership_status", "resolved" if row.user_id else "legacy_unresolved"
            ),
            "title": row.title,
            "mode": row.mode,
            "status": row.status,
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
            "last_message_at": row.last_message_at.isoformat()
            if row.last_message_at
            else None,
            "message_count": message_count,
            "pinned": bool(metadata.get("pinned", False)),
            "title_source": metadata.get("title_source", "initial"),
            "title_status": metadata.get("title_status", "pending"),
        }

    def list_conversations(
        self,
        project_id: str,
        user_id: str | None = None,
        *,
        include_archived: bool = False,
        keyword: str | None = None,
    ) -> list[dict]:
        with self.session_factory() as session:
            filters = [Conversation.project_id == project_id]
            if user_id is not None:
                filters.append(Conversation.user_id == user_id)
            if not include_archived:
                filters.append(Conversation.status != "archived")
            if keyword:
                filters.append(Conversation.title.ilike(f"%{keyword.strip()}%"))
            rows = session.scalars(
                select(Conversation).where(*filters).order_by(Conversation.updated_at.desc())
            ).all()
            return [
                self._conversation_dict(
                    row,
                    int(
                        session.scalar(
                            select(func.count(Message.id)).where(
                                Message.conversation_id == row.id
                            )
                        )
                        or 0
                    ),
                )
                for row in rows
            ]

    def get_conversation(self, conversation_id: str, user_id: str | None = None) -> dict | None:
        with self.session_factory() as session:
            statement = select(Conversation).where(Conversation.id == conversation_id)
            if user_id is not None:
                statement = statement.where(Conversation.user_id == user_id)
            row = session.scalar(statement)
            if row is None:
                return None
            count = int(
                session.scalar(
                    select(func.count(Message.id)).where(Message.conversation_id == row.id)
                )
                or 0
            )
            return self._conversation_dict(row, count)

    def create_conversation(
        self, project_id: str, user_id: str, title: str = "新对话", mode: str = "auto"
    ) -> dict:
        now = _now()
        normalized_title = title.strip() or "新对话"
        title_source = "manual" if normalized_title != "新对话" else "initial"
        row = Conversation(
            id=f"conv_{uuid4().hex[:12]}",
            project_id=project_id,
            user_id=user_id,
            title=normalized_title,
            mode=mode,
            status="active",
            created_at=now,
            updated_at=now,
            metadata_json={
                "title_source": title_source,
                "title_status": "manual" if title_source == "manual" else "pending",
            },
        )
        with self.session_factory() as session:
            session.add(row)
            session.commit()
            return self._conversation_dict(row)

    def update_conversation(
        self,
        conversation_id: str,
        changes: dict[str, Any],
        user_id: str | None = None,
    ) -> dict | None:
        with self.session_factory() as session:
            statement = select(Conversation).where(Conversation.id == conversation_id)
            if user_id is not None:
                statement = statement.where(Conversation.user_id == user_id)
            row = session.scalar(statement)
            if row is None:
                return None
            if "title" in changes and changes["title"] is not None:
                row.title = str(changes["title"]).strip() or "新对话"
                metadata = dict(row.metadata_json or {})
                source = str(changes.get("title_source") or "manual")
                metadata["title_source"] = source
                metadata["title_status"] = "generated" if source == "auto" else "manual"
                row.metadata_json = metadata
            if "status" in changes and changes["status"] in {"active", "archived"}:
                row.status = str(changes["status"])
            if "pinned" in changes:
                metadata = dict(row.metadata_json or {})
                metadata["pinned"] = bool(changes["pinned"])
                row.metadata_json = metadata
            row.updated_at = _now()
            session.commit()
            count = int(
                session.scalar(
                    select(func.count(Message.id)).where(Message.conversation_id == row.id)
                )
                or 0
            )
            return self._conversation_dict(row, count)

    def get_plan(self, task_id: str) -> dict | None:
        with self.session_factory() as session:
            task = session.get(Task, task_id)
            if task is None:
                return None
            metadata = dict(task.metadata_json or {})
            return {
                "task_id": task_id,
                "status": task.status,
                "plan": metadata.get("plan"),
                "route": metadata.get("route"),
                "waiting_user": task.status == "waiting_user",
            }

    def list_steps(self, task_id: str) -> list[dict]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(TaskStep).where(TaskStep.task_id == task_id).order_by(TaskStep.sequence)
            ).all()
            return [
                {
                    "id": row.id,
                    "task_id": row.task_id,
                    "step_id": row.step_id,
                    "sequence": row.sequence,
                    "task_type": row.task_type,
                    "tool_name": row.tool_name,
                    "description": row.description,
                    "status": row.status,
                    "progress": row.progress,
                    "depends_on": row.depends_on_json,
                    "input": row.input_json,
                    "output": row.output_json,
                    "risk_level": row.risk_level,
                    "requires_confirmation": row.requires_confirmation,
                }
                for row in rows
            ]

    def list_tool_calls(self, task_id: str) -> list[dict]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(ToolCall).where(ToolCall.task_id == task_id).order_by(ToolCall.started_at)
            ).all()
            return [
                {
                    "id": row.id,
                    "task_id": row.task_id,
                    "task_step_id": row.task_step_id,
                    "tool_name": row.tool_name,
                    "status": row.status,
                    "input_json": row.input_json,
                    "output_json": row.output_json,
                    "risk_level": row.risk_level,
                    "requires_confirmation": row.requires_confirmation,
                }
                for row in rows
            ]

    def list_confirmations(self, task_id: str) -> list[dict]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(Confirmation)
                .where(Confirmation.task_id == task_id)
                .order_by(Confirmation.requested_at)
            ).all()
            return [self._confirmation_dict(row) for row in rows]
