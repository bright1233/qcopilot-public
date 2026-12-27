import json
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app.agent.executor.result_synthesizer import synthesize_result
from app.agent.guards import AgentLoopGuard, GuardDecision
from app.agent.local_state import LocalStateManager
from app.agent.planner.plan_schema import TaskPlan
from app.agent.planner.plan_validator import PlanValidator
from app.agent.planner.task_planner import TaskPlanner
from app.agent.router.intent_router import IntentRouter
from app.agent.router.mode_resolver import ModeResolver
from app.agent.router.route_policy import SupervisorRouter
from app.agent.router.route_schema import RouteDecision, RouteResult
from app.agent.state import CopilotState
from app.core.config import Settings, get_settings
from app.memory.context import MemoryContextLoader
from app.memory.contracts import MemoryContext
from app.repositories.base import AgentRepository
from app.repositories.factory import governance_repository
from app.tools.executor import ToolExecutor
from app.tools.schemas import ToolContext
from app.workflow.schemas import LayerDescriptor


class AgentGraphDependencies:
    def __init__(
        self,
        repository: AgentRepository,
        mode_resolver: ModeResolver,
        intent_router: IntentRouter,
        planner: TaskPlanner,
        validator: PlanValidator,
        executor: ToolExecutor,
        domain_agent_dispatcher: Any | None = None,
        mission_adapter: Any | None = None,
        settings: Settings | None = None,
        memory_loader: MemoryContextLoader | None = None,
    ) -> None:
        self.repository = repository
        self.mode_resolver = mode_resolver
        self.intent_router = intent_router
        self.planner = planner
        self.validator = validator
        self.executor = executor
        self.domain_agent_dispatcher = domain_agent_dispatcher
        self.mission_adapter = mission_adapter
        self.settings = settings or get_settings()
        self.memory_loader = memory_loader or MemoryContextLoader(settings=self.settings)
        # Context bodies stay outside CopilotState so LangGraph checkpoints
        # retain only references, policy version and digest.
        self.ephemeral_memory_contexts: dict[str, MemoryContext] = {}


def _event(name: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"event": name, "data": data}


def resolve_selected_layer_descriptors(
    project_id: str, layer_ids: list[str]
) -> list[dict[str, Any]]:
    """Resolve browser-selected layer ids through the project governance boundary.

    The chat request carries ids only.  Public layer metadata is loaded from
    the server-side governance repository and normalized to the workflow
    ``LayerDescriptor`` contract.  When no ids are supplied, the current
    project's visible layers are used as the default context; this mirrors
    the map UI while keeping the selection server-owned.  Unknown ids are
    ignored here and will be rejected by workflow validation if the requested
    operation requires an input; no client-controlled URI is accepted.
    """

    if not project_id:
        return []
    tree = governance_repository.get_layers(project_id)
    by_id: dict[str, dict[str, Any]] = {}
    for group in tree.get("groups", []):
        for item in group.get("children", []):
            if isinstance(item, dict):
                by_id[str(item.get("id", ""))] = item
    requested_ids = [str(layer_id) for layer_id in layer_ids if str(layer_id)]
    if not requested_ids:
        requested_ids = [
            layer_id
            for layer_id, item in by_id.items()
            if bool(item.get("visible", False))
        ]
    descriptors: list[dict[str, Any]] = []
    for layer_id in requested_ids:
        item = by_id.get(str(layer_id))
        if item is None:
            continue
        raw_type = str(item.get("type", "vector"))
        layer_type = raw_type if raw_type in {"vector", "raster", "table", "file"} else "vector"
        descriptor = LayerDescriptor(
            id=str(item["id"]),
            project_id=project_id,
            name=str(item.get("name", "")),
            layer_type=layer_type,
            geometry_type=item.get("geometry_type"),
            crs=item.get("source_crs"),
            feature_count=item.get("feature_total"),
            metadata={
                key: item[key]
                for key in ("feature_endpoint", "raster_endpoint", "feature_key", "style_key")
                if item.get(key) is not None
            },
        )
        descriptors.append(descriptor.model_dump())
    return descriptors


def _resolve_binding(value: str, step_results: dict[str, dict[str, Any]]) -> Any:
    parts = value.split(".")
    current: Any = step_results.get(parts[0])
    for part in parts[1:]:
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def build_agent_graph(dependencies: AgentGraphDependencies, checkpointer: Any = None):
    graph = StateGraph(CopilotState)

    async def initialize(state: CopilotState) -> dict[str, Any]:
        if state.get("resume"):
            return {
                "status": "running",
                "current_phase": "resume",
                "event_batch": [_event("task.resumed", {"task_id": state["task_id"]})],
            }
        return {
            "status": "routing",
            "current_phase": "routing",
            "progress": 5,
            "event_batch": [_event("task.start", {"task_id": state["task_id"]})],
        }

    async def load_memory_context(state: CopilotState) -> dict[str, Any]:
        context = await dependencies.memory_loader.load_async(
            project_id=str(state.get("project_id") or ""),
            user_id=state.get("user_id")
            or state.get("client_context", {}).get("_actor_user_id"),
            conversation_id=state.get("conversation_id"),
            query=str(state.get("user_message") or ""),
            permissions=list(state.get("client_context", {}).get("_permissions", [])),
            task_id=state.get("task_id"),
        )
        dependencies.ephemeral_memory_contexts[str(state.get("task_id") or "")] = context
        refs = [item.reference.model_dump(mode="json") for item in context.items]
        return {
            "memory_refs": refs,
            "memory_digest": context.digest,
            "memory_policy_version": context.policy_version,
            "memory_load_status": context.status,
            "event_batch": [
                _event(
                    "memory.context.loaded",
                    {
                        "status": context.status,
                        "item_count": len(context.items),
                        "truncated_items": context.truncated_items,
                        "digest": context.digest,
                        "reason": context.reason,
                    },
                )
            ],
        }

    def memory_context_for(state: CopilotState) -> MemoryContext | None:
        return dependencies.ephemeral_memory_contexts.get(str(state.get("task_id") or ""))

    def clear_memory_context(state: CopilotState) -> None:
        """Release the process-local body once this graph run stops.

        Checkpoints retain only references.  Waiting runs are reloaded on
        resume, so retaining the body in the dependency object would only
        create an unbounded in-process cache.
        """

        dependencies.ephemeral_memory_contexts.pop(str(state.get("task_id") or ""), None)

    async def resolve_mode(state: CopilotState) -> dict[str, Any]:
        resolved = dependencies.mode_resolver.resolve(state["requested_mode"])
        return {
            "effective_mode": resolved.effective_mode,
            "status": "routing",
            "event_batch": [
                _event("mode.resolved", resolved.model_dump()),
                _event(
                    "router.start",
                    {
                        "message": "正在连接大模型并识别任务类型",
                        "taskPatch": {
                            "id": state["task_id"],
                            "progress": 5,
                            "message": "正在连接大模型",
                        },
                    },
                ),
            ],
        }

    async def route_intent(state: CopilotState) -> dict[str, Any]:
        if state.get("resume") and state.get("route"):
            if state.get("route_decision"):
                return {"status": "planning", "current_phase": "planning"}
            # Checkpoints created before the Supervisor contract can still be
            # resumed.  Derive and lock the decision once, without rerunning
            # model intent recognition.
            restored = RouteResult.model_validate(state["route"])
            decision = SupervisorRouter.decide(
                restored,
                effective_mode=state.get("effective_mode", "auto"),
                message=state.get("user_message"),
            )
            return {
                "route_decision": decision.model_dump(),
                "supervisor_decision": decision.model_dump(),
                "route_locked": True,
                "execution_mode": decision.execution_mode,
                "current_phase": "planning",
                "status": "planning",
                "event_batch": [_event("supervisor.route_decision", decision.model_dump())],
            }
        result = await dependencies.intent_router.route(
            state["user_message"],
            mode=state["effective_mode"],
            memory_context=memory_context_for(state),
        )
        route_data = result.model_dump()
        decision = SupervisorRouter.decide(
            result,
            effective_mode=state.get("effective_mode", "auto"),
            message=state.get("user_message"),
        )
        route_data["taskPatch"] = {
            "id": state["task_id"],
            "progress": 20,
            "message": "已完成任务类型识别",
        }
        events = [
            _event("router.result", route_data),
            _event("supervisor.route_decision", decision.model_dump()),
        ]
        return {
            "route": result.model_dump(),
            "route_decision": decision.model_dump(),
            "supervisor_decision": decision.model_dump(),
            "route_locked": True,
            "execution_mode": decision.execution_mode,
            "current_phase": "planning",
            "status": "planning",
            "progress": 20,
            "errors": [decision.clarification_question]
            if "explicit_mode_conflict" in decision.reason_codes
            and decision.clarification_question
            else [],
            "event_batch": events,
        }

    async def build_direct_plan(state: CopilotState) -> dict[str, Any]:
        route = RouteResult.model_validate(state["route"])
        plan = await dependencies.planner.plan(
            state["user_message"],
            route,
            mode=state["effective_mode"],
            memory_context=memory_context_for(state),
        )
        return {
            "plan": plan.model_dump(),
            "status": "planning",
            "current_phase": "validation",
            "progress": 35,
            "event_batch": [],
        }

    async def plan_complex_task(state: CopilotState) -> dict[str, Any]:
        route = RouteResult.model_validate(state["route"])
        events = [
            _event(
                "planner.start",
                {
                    "message": "正在规划任务步骤",
                    "taskPatch": {
                        "id": state["task_id"],
                        "progress": 25,
                        "message": "正在规划任务步骤",
                    },
                },
            )
        ]
        plan = await dependencies.planner.plan(
            state["user_message"],
            route,
            mode=state["effective_mode"],
            memory_context=memory_context_for(state),
        )
        events.append(
            _event(
                "planner.result",
                {
                    "plan_id": plan.plan_id,
                    "summary": plan.summary,
                    "steps": [step.model_dump() for step in plan.steps],
                    "requires_confirmation": plan.requires_confirmation,
                    "taskPatch": {
                        "id": state["task_id"],
                        "progress": 45,
                        "message": "工作流规划完成",
                    },
                },
            )
        )
        return {
            "plan": plan.model_dump(),
            "status": "planning",
            "current_phase": "validation",
            "progress": 45,
            "event_batch": events,
        }

    async def validate_plan(state: CopilotState) -> dict[str, Any]:
        plan = TaskPlan.model_validate(state["plan"])
        result = dependencies.validator.validate(plan, mode=state["effective_mode"])
        dependencies.repository.update_task(
            state["task_id"],
            plan=plan.model_dump(),
            route=state.get("route", {}),
            validation=result.model_dump(),
        )
        events = [_event("planner.validation", result.model_dump())]
        if not result.valid:
            events.append(
                _event("task.error", {"message": "计划校验失败。", "errors": result.errors})
            )
            return {
                "validation": result.model_dump(),
                "status": "failed",
                "current_phase": "error",
                "errors": result.errors,
                "event_batch": events,
            }
        return {
            "validation": result.model_dump(),
            "requires_confirmation": plan.requires_confirmation,
            "status": "planning",
            "current_phase": "execution",
            "progress": 55,
            "event_batch": events,
        }

    async def dispatch_mission(state: CopilotState) -> dict[str, Any]:
        """Publish a validated cross-domain plan to Mission Runtime."""

        if dependencies.mission_adapter is None:
            return {
                "status": "failed",
                "current_phase": "error",
                "errors": ["Mission Runtime adapter is not configured"],
                "event_batch": [
                    _event(
                        "task.error",
                        {"message": "跨域任务运行时尚未配置，无法安全委派。"},
                    )
                ],
            }
        try:
            result = dependencies.mission_adapter.dispatch(
                task_id=state["task_id"],
                plan=TaskPlan.model_validate(state["plan"]),
                project_id=state["project_id"],
                user_id=state.get("user_id"),
                conversation_id=state.get("conversation_id"),
                permissions=list(state.get("client_context", {}).get("_permissions", [])),
                selected_layers=list(state.get("selected_layers", [])),
            )
        except Exception as exc:
            return {
                "status": "failed",
                "current_phase": "error",
                "errors": [str(exc)[:500]],
                "event_batch": [
                    _event("mission.dispatch.failed", {"error_code": type(exc).__name__})
                ],
            }
        return {
            "status": "running",
            "current_phase": "async_worker",
            "progress": 75,
            "domain_run_refs": [
                {
                    "domain": "mission",
                    "run_id": result["run_id"],
                    "mission_id": result["mission_id"],
                    "outbox_id": result["outbox_id"],
                }
            ],
            "event_batch": [
                _event(
                    "mission.queued",
                    {
                        **result,
                        "taskPatch": {
                            "id": state["task_id"],
                            "progress": 75,
                            "message": "跨域任务已提交到 Mission Runtime",
                        },
                    },
                )
            ],
        }

    async def wait_for_confirmation(state: CopilotState) -> dict[str, Any]:
        plan = state.get("plan", {})
        clear_memory_context(state)
        route_decision = RouteDecision.model_validate(state.get("route_decision") or {})
        if route_decision.needs_user_clarification or state.get("route", {}).get("needs_user_clarification"):
            question = str(
                route_decision.clarification_question
                or state.get("route", {}).get("clarification_question")
                or "请补充任务上下文。"
            )
            dependencies.repository.update_task(
                state["task_id"], status="waiting_user", progress=20, message=question
            )
            return {
                "status": "waiting_user",
                "event_batch": [
                    _event(
                        "task.waiting_user",
                        {
                            "question": question,
                            "taskPatch": {
                                "id": state["task_id"],
                                "status": "waiting_user",
                                "progress": 20,
                                "message": question,
                            },
                        },
                    )
                ],
            }
        dependencies.repository.update_task(
            state["task_id"], status="waiting_user", progress=55, message="等待用户确认"
        )
        event_name = (
            "task.waiting_user"
            if state.get("route", {}).get("needs_user_clarification")
            else "user.confirmation.required"
        )
        confirmation = None
        if not state.get("route", {}).get("needs_user_clarification"):
            confirmation = dependencies.repository.request_confirmation(state["task_id"], plan)
        is_mcp_plan = any(
            str(step.get("tool_name", "")).startswith("mcp.") for step in plan.get("steps", [])
        )
        event_batch = [
            # This is still a TaskPlan.  The executable WorkflowDefinition is
            # produced only by workflow.generate after confirmation. Keep the
            # planner event separate so clients do not confuse the two.
            _event("planner.result", {"plan": plan}),
            _event(
                event_name,
                {
                    "task_id": state["task_id"],
                    "plan": plan,
                    "confirmation_id": confirmation.get("id") if confirmation else None,
                },
            ),
        ]
        if is_mcp_plan:
            event_batch.append(
                _event("mcp.tool.waiting_confirmation", {"task_id": state["task_id"]})
            )
        return {
            "status": "waiting_user",
            "event_batch": event_batch,
        }

    async def execute_tools(state: CopilotState) -> dict[str, Any]:
        plan = TaskPlan.model_validate(state["plan"])
        step_results = dict(state.get("step_results", {}))
        step_state = dict(state.get("step_state", {}))
        step_attempts = dict(state.get("step_attempts", {}))
        agent_local = dict(state.get("agent_local", {}))
        tool_results = list(state.get("tool_results", []))
        events: list[dict[str, Any]] = []
        stream_writer = get_stream_writer()
        guard = AgentLoopGuard(
            max_iterations=dependencies.settings.agent_max_iterations,
            timeout_seconds=dependencies.settings.agent_timeout_seconds,
            max_same_failure_reason=dependencies.settings.agent_max_same_failure_reason,
            no_progress_limit=dependencies.settings.agent_no_progress_limit,
        )
        ordered_ids = state.get("validation", {}).get("ordered_step_ids") or [
            step.id for step in sorted(plan.steps, key=lambda item: item.order)
        ]
        steps = {step.id: step for step in plan.steps}
        total = max(len(ordered_ids), 1)
        for index, step_id in enumerate(ordered_ids, start=1):
            current = steps[step_id]
            task = dependencies.repository.get_task(state["task_id"])
            if task and task.get("status") == "cancelled":
                clear_memory_context(state)
                return {
                    "status": "cancelled",
                    "event_batch": [
                        _event("task.error", {"status": "cancelled", "message": "任务已停止"})
                    ],
                }
            params = dict(current.inputs)
            step_state[current.id] = "running"
            step_attempts[current.id] = int(step_attempts.get(current.id, 0)) + 1
            local_namespace = str(current.capability or current.tool_name or "unknown")
            local_before = LocalStateManager.read({"agent_local": agent_local}, local_namespace)
            local_holder = {"agent_local": agent_local}
            LocalStateManager.commit(
                local_holder,
                local_namespace,
                {
                    "step_id": current.id,
                    "tool_name": current.tool_name,
                    "status": "running",
                    "attempt": step_attempts[current.id],
                },
                expected_version=int(local_before.get("version", 0) or 0),
            )
            agent_local = local_holder["agent_local"]
            for key, reference in current.input_bindings.items():
                params[key] = _resolve_binding(reference, step_results)
            if current.tool_name in {"workflow.generate", "workflow.execute"}:
                # Always use server-resolved project layers.  This prevents a
                # model or browser from replacing a governed layer with an
                # arbitrary storage URI or cross-project descriptor.
                params["selected_layers"] = state.get("selected_layers", [])
            if current.tool_name and current.tool_name.startswith("mcp."):
                # Project scope comes from the authenticated task context, never
                # from LLM-generated parameters or remote MCP metadata.
                params.setdefault("project_id", state["project_id"])
            if current.tool_name == "system.final_answer":
                params.update({"message": state["user_message"], "results": step_results})
            if current.tool_name == "data.query" and state.get("confirmed"):
                previous = step_results.get(current.id)
                previous_data = previous.get("data", {}) if isinstance(previous, dict) else {}
                if isinstance(previous_data, dict) and previous_data.get("plan_hash"):
                    params["confirmed_plan_hash"] = str(previous_data["plan_hash"])
            decision = guard.before_call(current.tool_name or "", params)
            if not decision.allowed:
                events.append(_guard_event(decision, current.tool_name, current.id))
                return {
                    "step_results": step_results,
                    "tool_results": tool_results,
                    "step_state": step_state,
                    "step_attempts": step_attempts,
                    "agent_local": agent_local,
                    "status": "failed",
                    "errors": [f"{decision.code}：{decision.reason}"],
                    "event_batch": events,
                }
            # Emit the start event through LangGraph's custom stream before
            # entering the potentially slow tool call.  Returning it in
            # ``event_batch`` would delay the event until this whole node
            # finishes and would make the UI look frozen.
            stream_writer(
                _event(
                    "tool.start",
                    {
                        "tool_name": current.tool_name,
                        "step_id": current.id,
                        "progress": round(55 + index / total * 35),
                        "taskPatch": {
                            "id": state["task_id"],
                            "progress": round(55 + index / total * 35),
                            "message": f"正在执行 {current.tool_name or '工具'}",
                        },
                    },
                )
            )
            context = ToolContext(
                user_id=state.get("user_id")
                or state.get("client_context", {}).get("_actor_user_id"),
                project_id=state["project_id"],
                conversation_id=state["conversation_id"],
                task_id=state["task_id"],
                step_id=current.id,
                permissions=list(state.get("client_context", {}).get("_permissions", [])),
                metadata={
                    "tool_name": current.tool_name,
                    "confirmation_id": state.get("mcp_confirmation_id"),
                    "query_confirmation_required": current.tool_name == "data.query"
                    and bool(state.get("client_context", {}).get("query_confirmation")),
                    "memory_refs": list(state.get("memory_refs", [])),
                    "memory_digest": state.get("memory_digest"),
                    "memory_policy_version": state.get("memory_policy_version"),
                    "memory_input_tokens": (
                        dependencies.ephemeral_memory_contexts.get(
                            str(state.get("task_id") or "")
                        ).input_tokens_estimate
                        if dependencies.ephemeral_memory_contexts.get(
                            str(state.get("task_id") or "")
                        )
                        else 0
                    ),
                },
            )
            use_domain_agent = bool(
                dependencies.domain_agent_dispatcher is not None
                and dependencies.domain_agent_dispatcher.is_enabled_for(
                    project_id=state.get("project_id"),
                    user_id=state.get("user_id"),
                    task_id=state["task_id"],
                )
            )
            if use_domain_agent:
                result = await dependencies.domain_agent_dispatcher.execute_step(
                    tool_id=current.tool_name or "",
                    description=current.description,
                    params=params,
                    tool_context=context,
                    mode=state["effective_mode"],
                    confirmed=state.get("confirmed", False),
                )
            else:
                result = await dependencies.executor.execute(
                    current.tool_name or "",
                    params,
                    context,
                    mode=state["effective_mode"],
                    confirmed=state.get("confirmed", False),
                )
            serialized = result.model_dump()
            step_state[current.id] = "completed" if result.success else "failed"
            local_holder = {"agent_local": agent_local}
            LocalStateManager.commit(
                local_holder,
                local_namespace,
                {
                    **LocalStateManager.compact_result(serialized),
                    "step_id": current.id,
                },
                expected_version=int(local_before.get("version", 0) or 0) + 1,
            )
            agent_local = local_holder["agent_local"]
            dependencies.repository.record_tool_call(
                {
                    "task_id": state["task_id"],
                    "task_step_id": current.id,
                    "tool_name": current.tool_name or "",
                    "risk_level": current.risk_level,
                    "input_json": params,
                    "output_json": serialized,
                    "status": "completed" if result.success else "failed",
                    "requires_confirmation": current.requires_confirmation,
                }
            )
            step_results[current.id] = serialized
            tool_results.append(serialized)
            events.append(
                _event(
                    "tool.complete" if result.success else "tool.error",
                    {"step_id": current.id, "tool_name": current.tool_name, "result": serialized},
                )
            )
            if result.success and current.tool_name == "workflow.generate":
                # Only this event carries an executable WorkflowDefinition;
                # the earlier planner.result event carries descriptive steps.
                events.append(_event("workflow.generated", result.data))
            progress_marker = json.dumps(
                {
                    "step_results": sorted(step_results),
                    "tool_result_count": len(tool_results),
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            progress_decision = guard.after_result(progress_marker)
            if not progress_decision.allowed:
                events.append(_guard_event(progress_decision, current.tool_name, current.id))
                return {
                    "step_results": step_results,
                    "tool_results": tool_results,
                    "step_state": step_state,
                    "step_attempts": step_attempts,
                    "agent_local": agent_local,
                    "status": "failed",
                    "errors": [f"{progress_decision.code}：{progress_decision.reason}"],
                    "event_batch": events,
                }
            if current.tool_name and current.tool_name.startswith("mcp."):
                events.insert(
                    -1,
                    _event(
                        "mcp.tool.started",
                        {"tool_name": current.tool_name, "step_id": current.id},
                    ),
                )
                if result.success:
                    events.append(
                        _event(
                            "mcp.tool.completed",
                            {
                                "tool_name": current.tool_name,
                                "step_id": current.id,
                                "execution_id": result.data.get("execution_id"),
                            },
                        )
                    )
                elif result.error and result.error.code == "MCP_UNKNOWN_OUTCOME":
                    events.append(
                        _event(
                            "mcp.tool.unknown_outcome",
                            {"tool_name": current.tool_name, "step_id": current.id},
                        )
                    )
            if (
                result.success
                and current.tool_name
                and current.tool_name.startswith("mcp.")
                and result.data.get("status") == "waiting_user"
            ):
                mcp_confirmation_id = result.data.get("execution_id")
                dependencies.repository.update_task(
                    state["task_id"],
                    status="waiting_user",
                    progress=75,
                    message="等待 MCP 高风险操作确认",
                    confirmation_id=mcp_confirmation_id,
                )
                events.append(
                    _event(
                        "mcp.tool.waiting_confirmation",
                        {
                            "task_id": state["task_id"],
                            "execution_id": mcp_confirmation_id,
                            "confirmation": result.data.get("confirmation", {}),
                        },
                    )
                )
                clear_memory_context(state)
                return {
                    "step_results": step_results,
                    "tool_results": tool_results,
                    "step_state": step_state,
                    "step_attempts": step_attempts,
                    "agent_local": agent_local,
                    "mcp_confirmation_id": mcp_confirmation_id,
                    "status": "waiting_user",
                    "event_batch": events,
                }
            if result.success and current.tool_name == "rag.search":
                rag_data = result.data
                summary = rag_data.get("retrieval_summary", {})
                events.extend(
                    [
                        _event(
                            "rag.query.analyzed",
                            {
                                "query": rag_data.get("query"),
                                "analysis": summary.get("analyzed", {}),
                            },
                        ),
                        _event(
                            "rag.kb.resolved",
                            {"count": summary.get("knowledge_base_count", 0)},
                        ),
                        _event("rag.vector.completed", {"count": summary.get("vector_count", 0)}),
                        _event("rag.lexical.completed", {"count": summary.get("lexical_count", 0)}),
                        _event("rag.fusion.completed", {"count": summary.get("fusion_count", 0)}),
                        _event("rag.rerank.completed", {"count": summary.get("rerank_count", 0)}),
                        _event("rag.evidence.ready", {"count": summary.get("evidence_count", 0)}),
                        _event(
                            "rag.citation.ready",
                            {
                                "count": len(rag_data.get("citations", [])),
                                "citations": rag_data.get("citations", []),
                                "answer": rag_data.get("answer", ""),
                                "query": rag_data.get("query", ""),
                                "no_evidence": bool(rag_data.get("no_evidence", False)),
                                "warnings": rag_data.get("warnings", []),
                                "answer_validation": rag_data.get("answer_validation", {}),
                            },
                        ),
                        _event("rag.answer.delta", {"delta": rag_data.get("answer", "")}),
                        _event(
                            "rag.complete",
                            {"evidence_count": summary.get("evidence_count", 0)},
                        ),
                    ]
                )
            if (
                result.success
                and current.tool_name == "data.query"
                and result.data.get("status") == "waiting_user"
            ):
                events.append(_event("query.result", {"result": result.data}))
                dependencies.repository.update_task(
                    state["task_id"],
                    status="waiting_user",
                    progress=75,
                    message=result.data.get("question", "等待补充查询上下文"),
                )
                events.append(
                    _event(
                        "task.waiting_user",
                        {
                            "task_id": state["task_id"],
                            "question": result.data.get("question"),
                            "candidate_layers": result.data.get("candidate_layers", []),
                            "query_plan_confirmation": True,
                        },
                    )
                )
                clear_memory_context(state)
                return {
                    "step_results": step_results,
                    "tool_results": tool_results,
                    "step_state": step_state,
                    "step_attempts": step_attempts,
                    "agent_local": agent_local,
                    "status": "waiting_user",
                    "event_batch": events,
                }
            if result.success and current.tool_name == "data.query":
                events.append(
                    _event(
                        "query.strategy.selected",
                        {
                            "strategy": result.data.get("strategy"),
                            "confidence": (result.data.get("strategy_decision") or {}).get(
                                "confidence"
                            ),
                            "reason_codes": (result.data.get("strategy_decision") or {}).get(
                                "reason_codes", []
                            ),
                        },
                    )
                )
                events.append(_event("query.result", {"result": result.data}))
            if result.success and result.data.get("layer"):
                events.append(_event("layer.created", {"layer": result.data["layer"]}))
            if not result.success:
                failure_reason = (
                    result.error.code
                    if result.error and result.error.code
                    else result.error.message
                    if result.error
                    else "UNKNOWN_TOOL_ERROR"
                )
                failure_decision = guard.record_failure(failure_reason)
                if not failure_decision.allowed:
                    events.append(_guard_event(failure_decision, current.tool_name, current.id))
                return {
                    "step_results": step_results,
                    "tool_results": tool_results,
                    "step_state": step_state,
                    "step_attempts": step_attempts,
                    "agent_local": agent_local,
                    "status": "failed",
                    "errors": [result.error.message if result.error else "工具执行失败"],
                    "event_batch": events,
                }
        return {
            "step_results": step_results,
            "tool_results": tool_results,
            "step_state": step_state,
            "step_attempts": step_attempts,
            "agent_local": agent_local,
            "current_phase": "synthesis",
            "status": "synthesizing",
            "progress": 92,
            "event_batch": events,
        }

    def _guard_event(
        decision: GuardDecision, tool_name: str | None, step_id: str
    ) -> dict[str, Any]:
        event_name = "tool.loop.blocked" if decision.code == "LOOP_DETECTED" else "agent.terminated"
        return _event(
            event_name,
            {
                "tool_name": tool_name,
                "step_id": step_id,
                "code": decision.code,
                "reason": decision.reason,
                "count": decision.count,
            },
        )

    async def synthesize(state: CopilotState) -> dict[str, Any]:
        answer = ""
        for result in reversed(state.get("tool_results", [])):
            if result.get("tool_name") != "system.final_answer" or not result.get("success"):
                continue
            answer = str(result.get("data", {}).get("answer", "")).strip()
            if answer:
                break
        if not answer:
            answer = synthesize_result(state["user_message"], state.get("tool_results", []))
        return {
            "final_answer": answer,
            "status": "synthesizing",
            "event_batch": [
                _event("message.delta", {"message_id": state["task_id"], "delta": answer}),
                _event(
                    "message.complete",
                    {
                        "message_id": state["task_id"],
                        "content": answer,
                        "taskPatch": {
                            "id": state["task_id"],
                            "progress": 98,
                            "message": "正在整理回答",
                        },
                    },
                ),
            ],
        }

    async def complete(state: CopilotState) -> dict[str, Any]:
        task = dependencies.repository.get_task(state["task_id"]) or {
            "id": state["task_id"],
            "status": "completed",
            "progress": 100,
            "message": "任务完成",
        }
        task = {**task, "status": "completed", "progress": 100, "message": "任务完成"}
        clear_memory_context(state)
        return {
            "status": "completed",
            "progress": 100,
            "event_batch": [
                _event(
                    "task.complete",
                    {"task": task, "answer": state.get("final_answer", "")},
                )
            ],
        }

    async def error(state: CopilotState) -> dict[str, Any]:
        status = "cancelled" if state.get("status") == "cancelled" else "failed"
        task = dependencies.repository.update_task(
            state["task_id"], status=status, message=(state.get("errors") or ["任务失败"])[0]
        )
        clear_memory_context(state)
        return {"status": status, "event_batch": [_event("task.error", {"task": task})]}

    def route_branch(state: CopilotState) -> str:
        if state.get("resume"):
            return "validate_plan"
        # The Supervisor's decision is the single routing contract for a new
        # turn. Older checkpoints are upgraded in ``route_intent`` before this
        # node is reached, so this branch never consults RouteResult fields.
        try:
            decision = RouteDecision.model_validate(
                state.get("route_decision") or {}
            )
        except Exception:
            return "error"
        if "explicit_mode_conflict" in decision.reason_codes:
            return "error"
        execution_mode = decision.execution_mode
        if execution_mode == "clarification":
            return "wait_for_confirmation"
        if execution_mode in {"plan_and_execute", "async_worker"}:
            # Development repositories without Mission persistence retain the
            # legacy plan path.  In production, validation_branch will hand an
            # async_worker plan to Mission Runtime after validation.
            return "plan_complex_task"
        if execution_mode in {"direct", "agent_team"}:
            return "build_direct_plan"
        return "error"

    def validation_branch(state: CopilotState) -> str:
        if not state.get("validation", {}).get("valid"):
            return "error"
        if state.get("requires_confirmation") and not state.get("confirmed"):
            return "wait_for_confirmation"
        try:
            execution_mode = RouteDecision.model_validate(
                state.get("route_decision") or {}
            ).execution_mode
        except Exception:
            return "error"
        if (
            execution_mode == "async_worker"
            and dependencies.mission_adapter is not None
        ):
            return "dispatch_mission"
        return "execute_tools"

    def execution_branch(state: CopilotState) -> str:
        if state.get("status") in {"failed", "cancelled"}:
            return "error"
        if state.get("status") == "waiting_user":
            return "waiting_user"
        return "synthesize"

    graph.add_node("initialize", initialize)
    graph.add_node("load_memory_context", load_memory_context)
    graph.add_node("resolve_mode", resolve_mode)
    graph.add_node("route_intent", route_intent)
    graph.add_node("build_direct_plan", build_direct_plan)
    graph.add_node("plan_complex_task", plan_complex_task)
    graph.add_node("validate_plan", validate_plan)
    graph.add_node("dispatch_mission", dispatch_mission)
    graph.add_node("wait_for_confirmation", wait_for_confirmation)
    graph.add_node("execute_tools", execute_tools)
    graph.add_node("synthesize", synthesize)
    graph.add_node("complete", complete)
    graph.add_node("error", error)
    graph.add_edge(START, "initialize")
    graph.add_edge("initialize", "load_memory_context")
    graph.add_edge("load_memory_context", "resolve_mode")
    graph.add_edge("resolve_mode", "route_intent")
    graph.add_conditional_edges(
        "route_intent",
        route_branch,
        {
            "validate_plan": "validate_plan",
            "wait_for_confirmation": "wait_for_confirmation",
            "build_direct_plan": "build_direct_plan",
            "plan_complex_task": "plan_complex_task",
            "error": "error",
        },
    )
    graph.add_edge("build_direct_plan", "validate_plan")
    graph.add_edge("plan_complex_task", "validate_plan")
    graph.add_conditional_edges(
        "validate_plan",
        validation_branch,
        {
            "error": "error",
            "wait_for_confirmation": "wait_for_confirmation",
            "dispatch_mission": "dispatch_mission",
            "execute_tools": "execute_tools",
        },
    )
    graph.add_edge("dispatch_mission", END)
    graph.add_edge("wait_for_confirmation", END)
    graph.add_conditional_edges(
        "execute_tools",
        execution_branch,
        {"error": "error", "synthesize": "synthesize", "waiting_user": END},
    )
    graph.add_edge("synthesize", "complete")
    graph.add_edge("complete", END)
    graph.add_edge("error", END)
    return graph.compile(checkpointer=checkpointer)
