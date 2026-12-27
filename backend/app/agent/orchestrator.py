import asyncio
import logging
from contextlib import suppress
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from app.agent.checkpoint import CheckpointFactory
from app.agent.contracts import EventEnvelope
from app.agent.graph import (
    AgentGraphDependencies,
    build_agent_graph,
    resolve_selected_layer_descriptors,
)
from app.agent.planner.plan_validator import PlanValidator
from app.agent.planner.task_planner import TaskPlanner
from app.agent.router.intent_router import IntentRouter
from app.agent.router.mode_resolver import ModeResolver
from app.agent.state import CopilotState
from app.agent.team_dispatcher import LangChainDomainTeamDispatcher
from app.agent.title import ConversationTitleGenerator, normalize_title
from app.core.config import Settings, get_settings
from app.llm.context import llm_call_context
from app.llm.gateway import LLMGateway, llm_gateway
from app.memory.service import memory_repository
from app.memory.summary import persist_conversation_summary
from app.mission.adapters.copilot_dispatch import CopilotMissionAdapter
from app.mission.runtime import MissionRepository
from app.repositories.base import AgentRepository
from app.schemas.models import ChatRequest
from app.tools.executor import ToolExecutor
from app.tools.registry import build_default_registry

logger = logging.getLogger(__name__)


@dataclass
class AgentEvent:
    event: str
    data: dict
    sequence: int | None = None
    envelope: EventEnvelope | None = None


def _event_envelope(
    state: CopilotState,
    event_name: str,
    event_data: dict,
    sequence: int,
) -> EventEnvelope:
    task_id = str(state.get("task_id") or "")
    return EventEnvelope(
        event_id=f"{task_id}:{sequence}",
        event_type=event_name,
        run_id=task_id,
        task_id=task_id,
        agent_run_id=str(state.get("agent_run_id") or "") or None,
        agent_id="copilot_supervisor",
        sequence=sequence,
        data=event_data,
    )


@dataclass
class AgentRun:
    state: CopilotState


def _record_gateway_trace(
    repository: AgentRepository,
    state: CopilotState,
    event_name: str,
    event_data: dict,
) -> None:
    """Persist trace metadata through the existing runtime repository boundary."""

    sink = getattr(repository, "record_agent_trace", None)
    if not callable(sink):
        return
    status = "running"
    if event_name in {"message.complete", "task.complete"} or event_name.endswith(".completed"):
        status = "completed"
    elif event_name in {"task.error", "task.failed"} or event_name.endswith(".failed"):
        status = "failed"
    elif event_name.endswith("waiting_user") or event_name.endswith("confirmation.required"):
        status = "waiting_user"
    tool_name = event_data.get("tool_name")
    sink(
        {
            "trace_id": str(state.get("agent_run_id") or state.get("request_id")),
            "request_id": str(state.get("request_id") or "req_unknown"),
            "session_id": str(state.get("conversation_id") or "") or None,
            "mission_id": state.get("client_context", {}).get("_mission_id"),
            "task_id": str(state.get("task_id") or ""),
            "project_id": str(state.get("project_id") or ""),
            "parent_trace_id": state.get("client_context", {}).get("_parent_trace_id"),
            "agent_name": event_name.split(".", 1)[0] or "qcopilot",
            "event_type": event_name,
            "model_provider": state.get("client_context", {}).get("_model_provider"),
            "model_name": state.get("client_context", {}).get("_model_name"),
            "input_token_count": event_data.get("input_token_count"),
            "output_token_count": event_data.get("output_token_count"),
            "latency_ms": event_data.get("latency_ms"),
            "tool_calls_json": [{"tool_name": tool_name}] if tool_name else [],
            "retry_count": event_data.get("retry_count", 0),
            "status": status,
            "error_code": (event_data.get("error") or {}).get("code")
            if isinstance(event_data.get("error"), dict)
            else event_data.get("error_code"),
            "cost_estimate": event_data.get("cost_estimate"),
        }
    )


class CopilotOrchestrator:
    def __init__(
        self,
        gateway: LLMGateway | None = None,
        checkpoint_factory: CheckpointFactory | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.gateway = gateway or llm_gateway
        self.settings = settings or get_settings()
        self.title_generator = ConversationTitleGenerator(self.gateway, self.settings)
        registry = build_default_registry(self.gateway, settings=self.settings)
        executor = ToolExecutor(registry)
        domain_dispatcher = (
            LangChainDomainTeamDispatcher(
                gateway=self.gateway,
                registry=registry,
                executor=executor,
                settings=self.settings,
            )
            if self.settings.agent_runtime.strip().lower() == "langchain"
            else None
        )
        self.checkpoint_factory = checkpoint_factory or CheckpointFactory()
        def build_dependencies(repository: AgentRepository) -> AgentGraphDependencies:
            mission_adapter = None
            mission_database_url = getattr(repository, "database_url", None)
            if mission_database_url and self.settings.outbox_enabled:
                mission_adapter = CopilotMissionAdapter(
                    MissionRepository(str(mission_database_url)),
                    settings=self.settings,
                    registry=registry,
                )
            return AgentGraphDependencies(
                repository=repository,
                mode_resolver=ModeResolver(),
                intent_router=IntentRouter(self.gateway, settings=self.settings),
                planner=TaskPlanner(self.gateway, registry, settings=self.settings),
                validator=PlanValidator(registry),
                executor=executor,
                domain_agent_dispatcher=domain_dispatcher,
                mission_adapter=mission_adapter,
                settings=self.settings,
            )

        self.dependencies_factory = build_dependencies
        self.runs: dict[str, AgentRun] = {}

    async def startup(self) -> None:
        await self.checkpoint_factory.startup()

    async def shutdown(self) -> None:
        await self.checkpoint_factory.shutdown()

    async def stream(
        self,
        payload: ChatRequest,
        repository: AgentRepository,
        *,
        task_id: str | None = None,
        confirmed: bool = False,
        resume: bool = False,
        initial_state: CopilotState | None = None,
    ) -> AsyncIterator[AgentEvent]:
        conversation_id = payload.conversation_id or f"conv_{uuid4().hex[:12]}"
        task = repository.get_task(task_id) if task_id else None
        if task is None:
            task = repository.create_task(
                payload.project_id,
                payload.mode,
                "正在分析",
                status="running",
                conversation_id=conversation_id,
                user_message=payload.message,
                user_id=payload.client_context.get("_actor_user_id"),
            )
        if initial_state is None and resume and task_id:
            initial_state = repository.load_agent_run(task_id)
        state: CopilotState = initial_state or {
            "request_id": f"req_{uuid4().hex[:12]}",
            "task_id": task["id"],
            "conversation_id": conversation_id,
            "project_id": payload.project_id,
            "user_id": payload.client_context.get("_actor_user_id"),
            "requested_mode": payload.mode,
            "effective_mode": payload.mode,
            "user_message": payload.message,
            "selected_layer_ids": payload.selected_layer_ids,
            "selected_layers": resolve_selected_layer_descriptors(
                payload.project_id, payload.selected_layer_ids
            ),
            "client_context": payload.client_context,
            "route_decision": {},
            "route_locked": False,
            "execution_mode": "direct",
            "current_phase": "routing",
            "supervisor_decision": {},
            "agent_local": {},
            "step_state": {},
            "step_attempts": {},
            "recovery_count": 0,
            "domain_run_refs": [],
            "step_results": {},
            "tool_results": [],
            "status": "pending",
            "progress": 0,
            "confirmed": confirmed,
            "resume": resume,
            "errors": [],
            "memory_refs": [],
            "memory_digest": "",
            "memory_policy_version": self.settings.memory_policy_version,
            "memory_load_status": "disabled",
        }
        state["agent_run_id"] = state.get("agent_run_id") or f"run_{uuid4().hex[:12]}"
        if state.get("selected_layer_ids") and not state.get("selected_layers"):
            state["selected_layers"] = resolve_selected_layer_descriptors(
                str(state.get("project_id") or payload.project_id),
                list(state.get("selected_layer_ids") or []),
            )
        state["confirmed"] = confirmed
        state["resume"] = resume
        if not resume:
            sequence = repository.record_event(task["id"], "task.start", {"task": task})
            _record_gateway_trace(repository, state, "task.start", {"task": task})
            envelope = _event_envelope(state, "task.start", {"task": task}, sequence)
            yield AgentEvent(envelope.event_type, envelope.data, sequence, envelope)
        dependencies = self.dependencies_factory(repository)
        graph = build_agent_graph(dependencies, self.checkpoint_factory.create())
        # Conversation history is shared by turns, but LangGraph's working
        # state is turn-scoped. Reusing conversation_id here caused a new
        # query to inherit the previous turn's route/plan/workflow state.
        config = self.checkpoint_factory.config(task["id"], task["id"], state.get("agent_run_id"))
        current = dict(state)
        deferred_final_message: dict[str, Any] | None = None
        deferred_completion_event: AgentEvent | None = None
        deferred_task_complete_data: dict[str, Any] | None = None
        heartbeat_interval = max(
            5.0, min(30.0, float(self.settings.run_lease_seconds) / 3.0)
        )

        async def renew_task_lease() -> None:
            while True:
                await asyncio.sleep(heartbeat_interval)
                try:
                    # Renewal is conditional on a live task. A separate
                    # transaction cannot resurrect a cancelled or timed-out
                    # task, and it never overwrites progress or metadata.
                    renewed = await asyncio.to_thread(repository.renew_task_lease, task["id"])
                    if not renewed:
                        return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # lease renewal is observable and retryable
                    logger.warning(
                        "agent_task_lease_renewal_failed task_id=%s error_type=%s",
                        task["id"],
                        type(exc).__name__,
                    )

        lease_task = asyncio.create_task(renew_task_lease())
        try:
            with llm_call_context(
                task_id=task["id"],
                conversation_id=conversation_id,
                agent_run_id=state.get("agent_run_id"),
                sink=repository.log_llm_call,
            ):
                async for stream_item in graph.astream(
                    state, stream_mode=["updates", "custom"], config=config
                ):
                    # LangGraph emits ``(mode, chunk)`` for a multi-mode
                    # stream.  Custom chunks are already runtime events;
                    # normal updates retain the existing node-state shape.
                    if (
                        isinstance(stream_item, tuple)
                        and len(stream_item) == 2
                        and stream_item[0] == "custom"
                    ):
                        updates = [{"event_batch": [stream_item[1]]}]
                    else:
                        update = (
                            stream_item[1]
                            if isinstance(stream_item, tuple) and len(stream_item) == 2
                            else stream_item
                        )
                        updates = list(update.values()) if isinstance(update, dict) else []
                    for node_update in updates:
                        if not isinstance(node_update, dict):
                            continue
                        current.update(node_update)
                        for raw_event in node_update.get("event_batch", []):
                            event_name = raw_event.get("event")
                            if event_name == "task.start" and not resume:
                                continue
                            event_data = raw_event.get("data", {})
                            if event_name == "task.complete":
                                deferred_task_complete_data = event_data
                                continue
                            task_patch = event_data.get("taskPatch")
                            if isinstance(task_patch, dict):
                                allowed_patch = {
                                    key: task_patch[key]
                                    for key in ("status", "progress", "message")
                                    if key in task_patch
                                }
                                if allowed_patch:
                                    repository.update_task(task["id"], **allowed_patch)
                            sequence = repository.record_event(task["id"], event_name, event_data)
                            _record_gateway_trace(repository, state, event_name, event_data)
                            if event_name == "message.complete":
                                deferred_final_message = {
                                    "content": event_data.get("content", ""),
                                    "data": event_data,
                                    "source_event_id": f"{task['id']}:{sequence}",
                                }
                            if event_name == "task.error":
                                error_message = str(
                                    event_data.get("message")
                                    or (event_data.get("task") or {}).get("message")
                                    or "任务执行失败，请稍后重试。"
                                )
                                repository.add_message(
                                    conversation_id,
                                    task["id"],
                                    "assistant",
                                    "error",
                                    error_message,
                                    {**event_data, "error_message": error_message},
                                    source_event_id=f"{task['id']}:{sequence}",
                                )
                            envelope = _event_envelope(state, event_name, event_data, sequence)
                            if event_name == "message.complete":
                                deferred_completion_event = AgentEvent(
                                    envelope.event_type,
                                    envelope.data,
                                    envelope.sequence,
                                    envelope,
                                )
                                continue
                            yield AgentEvent(
                                envelope.event_type,
                                envelope.data,
                                envelope.sequence,
                                envelope,
                            )
        except Exception as exc:
            # Do not expose provider responses or credentials through the SSE
            # channel.  The concrete exception type is enough for logs/traces.
            safe_message = "模型服务暂时不可用，请稍后重试。"
            current.update({"status": "failed", "errors": [safe_message]})
            failed_task = repository.update_task(
                task["id"],
                status="failed",
                progress=int(current.get("progress", 0) or 0),
                message=safe_message,
                error_code=type(exc).__name__,
                error_message=safe_message,
            )
            event_data = {
                "task": failed_task,
                "message": safe_message,
                "error_code": type(exc).__name__,
            }
            sequence = repository.record_event(task["id"], "task.error", event_data)
            _record_gateway_trace(repository, current, "task.error", event_data)
            repository.add_message(
                conversation_id,
                task["id"],
                "assistant",
                "error",
                safe_message,
                event_data,
                source_event_id=f"{task['id']}:{sequence}",
            )
            envelope = _event_envelope(current, "task.error", event_data, sequence)
            yield AgentEvent(
                envelope.event_type,
                envelope.data,
                envelope.sequence,
                envelope,
            )
        finally:
            lease_task.cancel()
            with suppress(asyncio.CancelledError):
                await lease_task
        final_state = current
        if final_state.get("status") == "waiting_user":
            self.runs[task["id"]] = AgentRun(state=final_state)
        else:
            self.runs.pop(task["id"], None)
        final_status = final_state.get("status", "unknown")
        atomic_completion = getattr(repository, "complete_task_with_message_and_outbox", None)
        if callable(atomic_completion) and final_status == "completed":
            atomic_completion(task["id"], final_state, final_status, deferred_final_message)
        else:
            if deferred_final_message:
                repository.add_message(
                    conversation_id,
                    task["id"],
                    "assistant",
                    "text",
                    deferred_final_message.get("content", ""),
                    deferred_final_message.get("data", {}),
                    source_event_id=deferred_final_message.get("source_event_id"),
                )
            repository.save_agent_run(task["id"], final_state, final_status)
            if final_status in {"completed", "failed", "cancelled", "timed_out"}:
                task_changes = {"status": final_status}
                if final_status == "completed":
                    task_changes["progress"] = 100
                repository.update_task(task["id"], **task_changes)
        if deferred_completion_event is not None:
            yield deferred_completion_event
            title_event = await self._maybe_generate_title(
                repository,
                state,
                str((deferred_final_message or {}).get("content", "")),
            )
            if title_event:
                title_sequence = repository.record_event(
                    task["id"], "conversation.updated", title_event
                )
                envelope = _event_envelope(
                    state,
                    "conversation.updated",
                    title_event,
                    title_sequence,
                )
                yield AgentEvent(
                    envelope.event_type,
                    envelope.data,
                    envelope.sequence,
                    envelope,
                )
        if deferred_task_complete_data is not None:
            sequence = repository.record_event(
                task["id"], "task.complete", deferred_task_complete_data
            )
            _record_gateway_trace(repository, current, "task.complete", deferred_task_complete_data)
            envelope = _event_envelope(
                current,
                "task.complete",
                deferred_task_complete_data,
                sequence,
            )
            yield AgentEvent(
                envelope.event_type,
                envelope.data,
                envelope.sequence,
                envelope,
            )
        if (
            final_state.get("status") == "completed"
            and self.settings.memory_read_enabled
            and final_state.get("user_id")
        ):
            try:
                persist_conversation_summary(
                    repository,
                    memory_repository,
                    project_id=str(final_state.get("project_id") or payload.project_id),
                    conversation_id=conversation_id,
                    user_id=str(final_state.get("user_id")),
                )
            except Exception as exc:
                logger.warning(
                    "conversation_memory_summary_failed error_type=%s",
                    type(exc).__name__,
                )

    async def _maybe_generate_title(
        self,
        repository: AgentRepository,
        state: CopilotState,
        answer: str,
    ) -> dict | None:
        conversation_id = str(state.get("conversation_id") or "")
        user_message = str(state.get("user_message") or "")
        if not conversation_id or not user_message:
            return None
        claim = getattr(repository, "claim_conversation_title", None)
        if not callable(claim) or not claim(conversation_id):
            return None
        project_name = str((state.get("client_context") or {}).get("project_name") or "")
        try:
            title = await self.title_generator.generate(user_message, answer, project_name)
        except Exception as exc:  # title generation must never fail the task
            logger.warning("conversation_title_generation_failed error_type=%s", type(exc).__name__)
            title = normalize_title(None, user_message)
        updated = repository.update_conversation(
            conversation_id,
            {"title": title, "title_source": "auto"},
        )
        if not updated:
            return None
        return {
            "conversation_id": conversation_id,
            "title": updated.get("title", title),
            "updated_at": updated.get("updated_at"),
        }

    async def resume(
        self,
        task_id: str,
        approved: bool,
        repository: AgentRepository,
        confirmation_id: str | None = None,
        comment: str = "",
    ) -> AsyncIterator[AgentEvent]:
        run = self.runs.get(task_id)
        task = repository.get_task(task_id)
        if run is None:
            restored = repository.load_agent_run(task_id)
            if restored:
                run = AgentRun(state=restored)
                self.runs[task_id] = run
        if not run or not task:
            yield AgentEvent(
                "task.error", {"status": "failed", "message": "任务不存在或不可恢复。"}
            )
            return
        confirmation = repository.resolve_confirmation(
            task_id,
            confirmation_id or task.get("confirmation_id"),
            "approve" if approved else "reject",
            comment,
        )
        if (
            confirmation
            and confirmation.get("status") == "approved"
            and task.get("status") == "completed"
        ):
            yield AgentEvent("task.complete", {"task": task, "idempotent": True})
            return
        if not approved:
            cancelled = repository.cancel_task(task_id)
            self.runs.pop(task_id, None)
            yield AgentEvent("task.error", {"task": cancelled, "status": "cancelled"})
            return
        payload = ChatRequest(
            project_id=run.state["project_id"],
            conversation_id=run.state["conversation_id"],
            mode=run.state["requested_mode"],
            message=run.state["user_message"],
        )
        async for event in self.stream(
            payload,
            repository,
            task_id=task_id,
            confirmed=True,
            resume=True,
            initial_state=run.state,
        ):
            yield event

    async def retry_stream(
        self, task_id: str, repository: AgentRepository
    ) -> AsyncIterator[AgentEvent]:
        task = repository.get_task(task_id)
        restored = repository.load_agent_run(task_id)
        if not task or not restored:
            yield AgentEvent(
                "task.error", {"status": "failed", "message": "任务不存在或不可重试。"}
            )
            return
        if task.get("status") not in {"failed", "cancelled"}:
            yield AgentEvent(
                "task.error", {"status": "failed", "message": "当前任务状态不可重试。"}
            )
            return
        repository.update_task(task_id, status="running", message="正在重试")
        payload = ChatRequest(
            project_id=restored["project_id"],
            conversation_id=restored["conversation_id"],
            mode=restored["requested_mode"],
            message=restored["user_message"],
        )
        async for event in self.stream(
            payload,
            repository,
            task_id=task_id,
            confirmed=True,
            resume=True,
            initial_state=restored,
        ):
            yield event

    def cancel(self, task_id: str, repository: AgentRepository) -> dict | None:
        self.runs.pop(task_id, None)
        return repository.cancel_task(task_id)


copilot_orchestrator = CopilotOrchestrator()
