from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.core.config import Settings, get_settings
from app.mission.agents import AgentRegistry
from app.mission.budget import (
    CostLedger,
    MissionBudgetPolicy,
    MissionBudgetRuntime,
    MissionBudgetUsage,
)
from app.mission.condition import ConditionError, MissionConditionEvaluator
from app.mission.context import ContextRef, MissionContextRepository, SharedMissionContext
from app.mission.delegation import DelegationRequest, DelegationResult
from app.mission.evidence import EvidenceRef, MissionEvidenceRegistry
from app.mission.permission import PermissionPropagator, PermissionSnapshot
from app.mission.plan import MissionPlan, MissionPlanValidator
from app.mission.runtime import MissionRepository, MissionScheduler
from app.mission.specialized import (
    AgentToolCall,
    DataAgent,
    GISAgent,
    KnowledgeAgent,
    MCPAgent,
    ReportAgentAdapter,
)
from app.runtime.dependencies import RuntimeDependencyResolver
from app.runtime.registry import WorkerCapabilityRegistry
from app.tools.executor import ToolExecutor
from app.tools.registry import ToolRegistry
from app.tools.schemas import ToolContext


class SupervisorError(ValueError):
    """Raised when a Mission cannot be safely submitted or resumed."""


class MissionSupervisor:
    """Structured Mission orchestration over the existing runtimes and registry."""

    def __init__(
        self,
        repository: MissionRepository,
        tool_registry: ToolRegistry,
        agent_registry: AgentRegistry,
        *,
        executor: ToolExecutor | Any | None = None,
        max_iterations: int = 64,
        settings: Settings | None = None,
    ) -> None:
        self.repository = repository
        self.tool_registry = tool_registry
        self.agent_registry = agent_registry
        self.executor = executor or ToolExecutor(tool_registry)
        self.settings = settings or get_settings()
        self.scheduler = MissionScheduler(repository)
        self.validator = MissionPlanValidator(tool_registry, agent_registry)
        self.max_iterations = max_iterations
        self.context_repository = MissionContextRepository(repository.database_url)
        self.evidence_registry = MissionEvidenceRegistry(repository.database_url)
        self.cost_ledger = CostLedger(repository.database_url)
        self.permission_propagator = PermissionPropagator()
        self.condition_evaluator = MissionConditionEvaluator()
        self.capability_registry = WorkerCapabilityRegistry()
        self.agents = {
            "data_agent": DataAgent(
                tool_registry, agent_registry, self.executor, settings=self.settings
            ),
            "knowledge_agent": KnowledgeAgent(
                tool_registry, agent_registry, self.executor, settings=self.settings
            ),
            "gis_agent": GISAgent(
                tool_registry, agent_registry, self.executor, settings=self.settings
            ),
            "mcp_agent": MCPAgent(
                tool_registry, agent_registry, self.executor, settings=self.settings
            ),
            "report_agent": ReportAgentAdapter(
                tool_registry, agent_registry, self.executor, settings=self.settings
            ),
        }

    def submit(
        self,
        plan: MissionPlan,
        *,
        mission_id: str,
        run_id: str,
        title: str | None = None,
        owner_user_id: str | None = None,
        conversation_id: str | None = None,
    ) -> str:
        validation = self.validator.validate(plan, expected_project_id=plan.project_id)
        if not validation.valid:
            raise SupervisorError("; ".join(validation.errors))
        self.repository.create_mission(
            plan,
            mission_id=mission_id,
            title=title,
            owner_user_id=owner_user_id,
        )
        self.repository.create_run(
            mission_id,
            run_id=run_id,
            conversation_id=conversation_id,
        )
        self.repository.record_event(
            run_id,
            "mission.planning.completed",
            {"plan_version": plan.plan_version, "ordered_steps": validation.ordered_step_ids},
        )
        return run_id

    async def run(
        self,
        run_id: str,
        *,
        calls_by_step: Mapping[str, list[AgentToolCall]],
        context: ToolContext,
        permission_snapshot: dict[str, Any],
        input_refs_by_step: Mapping[str, list[ContextRef]] | None = None,
    ) -> dict[str, Any]:
        input_refs_by_step = input_refs_by_step or {}
        initial = self.repository.get_run_snapshot(run_id)
        if initial is None:
            raise SupervisorError(f"Mission run not found: {run_id}")
        expected_project_id = str(initial["mission"].get("project_id") or "")
        if not expected_project_id or context.project_id != expected_project_id:
            raise SupervisorError("Mission context project scope denied")
        snapshot_project_id = str(permission_snapshot.get("project_id") or expected_project_id)
        if snapshot_project_id != expected_project_id:
            raise SupervisorError("Mission permission snapshot project scope denied")
        if initial["run"]["status"] == "cancelled":
            return initial
        if initial["run"]["status"] == "paused":
            return initial
        if initial["run"]["cancel_requested"]:
            self.repository.cancel_run(run_id)
            return self.repository.get_run_snapshot(run_id) or initial
        self._recover_interrupted_steps(run_id)
        self.repository.update_run_status(run_id, "running")
        for _ in range(self.max_iterations):
            ready = self.scheduler.tick(run_id)
            if not ready:
                snapshot = self.repository.get_run_snapshot(run_id)
                if snapshot is None:
                    raise SupervisorError(f"Mission run not found: {run_id}")
                if snapshot["run"]["status"] in {
                    "paused",
                    "waiting_user",
                    "waiting_dependency",
                }:
                    return snapshot
                statuses = list(snapshot["steps"].values())
                all_terminal = statuses and all(
                    item["status"] in {"completed", "skipped"} for item in statuses
                )
                if snapshot["run"]["cancel_requested"]:
                    self.repository.update_run_status(run_id, "cancelled")
                elif all_terminal:
                    self.repository.update_run_status(run_id, "completed")
                elif any(item["status"] == "failed" for item in statuses):
                    self.repository.update_run_status(run_id, "failed")
                elif any(item["status"] == "waiting_user" for item in statuses):
                    self.repository.update_run_status(run_id, "waiting_user")
                elif any(item["status"] == "waiting_dependency" for item in statuses):
                    self.repository.update_run_status(run_id, "waiting_dependency")
                return self.repository.get_run_snapshot(run_id) or snapshot
            for step_key in ready:
                condition = self._evaluate_condition(run_id, step_key)
                if condition is not None and not condition.matched:
                    self.repository.set_step_status(
                        run_id,
                        step_key,
                        "skipped",
                        output={
                            "status": "skipped",
                            "reason": "condition_not_matched",
                            "condition": condition.model_dump(mode="json"),
                        },
                    )
                    self.repository.record_event(
                        run_id,
                        "mission.condition.evaluated",
                        {
                            "step_id": step_key,
                            "matched": False,
                            "reason_code": condition.reason_code,
                        },
                    )
                    continue
                calls = calls_by_step.get(step_key, [])
                await self.execute_step(
                    run_id,
                    step_key,
                    calls=calls,
                    context=context,
                    permission_snapshot=permission_snapshot,
                    input_refs=input_refs_by_step.get(step_key, []),
                )
        raise SupervisorError("Mission scheduler iteration limit exceeded")

    def _recover_interrupted_steps(self, run_id: str) -> None:
        snapshot = self.repository.get_run_snapshot(run_id)
        if snapshot is None:
            raise SupervisorError(f"Mission run not found: {run_id}")
        for step_key, step in snapshot["steps"].items():
            if step["status"] != "running":
                continue
            definition = self.repository.get_step_definition(run_id, step_key)
            delegation_id = definition.get("delegation_id")
            delegation = self.repository.get_delegation(delegation_id) if delegation_id else None
            if delegation and delegation["status"] == "completed":
                self.repository.complete_step(
                    run_id, step_key, delegation.get("result") or {}
                )
                self.repository.record_event(
                    run_id,
                    "mission.recovery.step_reconciled",
                    {"step_id": step_key, "delegation_id": delegation_id},
                )
                continue
            non_idempotent = False
            for tool_id in definition["allowed_tools"]:
                tool = self.tool_registry.get(tool_id).definition
                if not tool.idempotent or tool.side_effect in {"write", "external_side_effect"}:
                    non_idempotent = True
                    break
            if non_idempotent:
                self.repository.set_step_status(
                    run_id,
                    step_key,
                    "waiting_user",
                    error_code="MISSION_UNKNOWN_OUTCOME",
                    error_message=(
                        "Mission Worker restarted while a non-idempotent child outcome "
                        "was unconfirmed; manual reconciliation is required."
                    ),
                )
                self.repository.record_event(
                    run_id,
                    "mission.recovery.unknown_outcome",
                    {"step_id": step_key, "delegation_id": delegation_id},
                )
                continue
            self.repository.reset_interrupted_step(run_id, step_key)
            self.repository.record_event(
                run_id,
                "mission.recovery.step_requeued",
                {"step_id": step_key, "delegation_id": delegation_id},
            )

    def _evaluate_condition(self, run_id: str, step_key: str):
        definition = self.repository.get_step_definition(run_id, step_key)
        condition = definition.get("condition")
        if not condition:
            return None
        snapshot = self.repository.get_run_snapshot(run_id)
        if snapshot is None:
            raise SupervisorError(f"Mission run not found: {run_id}")
        project_id = snapshot["mission"]["project_id"]
        items = self.context_repository.list(run_id, project_id=project_id)
        facts: dict[str, Any] = {}

        def assign(path: str, value: Any) -> None:
            parts = path.split(".")
            current = facts
            for part in parts[:-1]:
                child = current.setdefault(part, {})
                if not isinstance(child, dict):
                    return
                current = child
            current[parts[-1]] = value

        for item in items:
            assign(item.key, item.value)
            if item.item_type != "fact":
                continue
            value = item.value.get("value")
            assign(item.key, value)
            parts = item.key.split(".")
            if len(parts) >= 3 and parts[-2] == "fact":
                # Stable short form for plans: data.row_count instead of
                # depending on the internal persistence key.
                step_name = parts[-3]
                assign(f"{step_name}.{'.'.join(parts[-1:])}", value)
        try:
            result = self.condition_evaluator.evaluate(condition, facts)
        except ConditionError as exc:
            self.repository.set_step_status(
                run_id,
                step_key,
                "failed",
                error_code="CONDITION_FACT_MISSING",
                error_message=str(exc),
            )
            self.repository.record_event(
                run_id,
                "mission.condition.failed",
                {"step_id": step_key, "error": str(exc)},
            )
            raise SupervisorError(str(exc)) from exc
        self.repository.record_event(
            run_id,
            "mission.condition.evaluated",
            {
                "step_id": step_key,
                "matched": result.matched,
                "fact_ref": result.fact_ref,
                "reason_code": result.reason_code,
            },
        )
        self.evidence_registry.save_decision(
            run_id,
            decision_type="mission_condition",
            decision="continue" if result.matched else "skip",
            reason_summary=(
                f"{result.fact_ref} {result.operator} {result.expected_value!r} "
                f"{'满足' if result.matched else '未满足'}"
            ),
            source_refs=[],
            made_by="supervisor",
        )
        return result

    async def execute_step(
        self,
        run_id: str,
        step_key: str,
        *,
        calls: list[AgentToolCall],
        context: ToolContext,
        permission_snapshot: dict[str, Any],
        input_refs: list[ContextRef],
    ) -> DelegationResult:
        definition = self.repository.get_step_definition(run_id, step_key)
        if definition["step_run_status"] not in {"ready", "pending"}:
            raise SupervisorError(f"step is not dispatchable: {step_key}")
        dependency = self._resolve_step_dependencies(definition)
        if dependency is not None and dependency.status != "ready":
            message = dependency.reason
            self.repository.set_step_status(
                run_id,
                step_key,
                "waiting_dependency",
                error_code="MISSION_DEPENDENCY_UNAVAILABLE",
                error_message=message,
            )
            self.repository.record_event(
                run_id,
                "mission.dependency.waiting",
                {
                    "step_id": step_key,
                    "required_capabilities": dependency.required_capabilities,
                    "missing_capabilities": dependency.missing_capabilities,
                    "selected_route": dependency.selected_route,
                    "reason": dependency.reason,
                },
            )
            return DelegationResult(
                status="waiting_dependency",
                summary="Mission 等待真实 Runtime 依赖恢复",
                missing_information=dependency.missing_capabilities,
                warnings=["MISSION_DEPENDENCY_UNAVAILABLE"],
            )
        calls = list(calls)
        budget_runtime = self._budget_runtime(run_id)
        try:
            budget_runtime.consume(tool_calls=len(calls), delegations=1)
        except Exception as exc:
            self.repository.record_event(
                run_id,
                "mission.budget.exceeded",
                {"step_run_id": definition["step_run_id"], "error": str(exc)},
            )
            self.repository.set_step_status(
                run_id,
                step_key,
                "failed",
                error_code="MISSION_BUDGET_EXCEEDED",
                error_message=str(exc),
            )
            raise
        self._require_permission(run_id, context, permission_snapshot, definition, calls)
        self.repository.mark_step_running(run_id, step_key)
        request = DelegationRequest(
            delegation_id=f"delegation_{run_id}_{step_key}_{definition['attempt']}",
            mission_run_id=run_id,
            step_id=definition["id"],
            agent_id=definition["agent_id"],
            goal=definition["goal"],
            project_id=context.project_id or "",
            input_refs=input_refs,
            allowed_tool_ids=definition["allowed_tools"],
            expected_output_schema=definition["output_contract"],
            evidence_requirements=list(definition["evidence_policy"].get("required_refs", [])),
            artifact_requirements=list(definition["evidence_policy"].get("artifacts", [])),
            permission_snapshot=permission_snapshot,
            budget=definition["budget"] or {"max_tool_calls": len(calls)},
            timeout_seconds=int(definition["budget"].get("timeout_seconds", 300)),
            retry_policy={
                "max_retries": int(definition["budget"].get("max_retries", 0)),
                # The durable step attempt is incremented by restart
                # recovery.  Delegation's unique (step_run_id, attempt)
                # identity must follow that value or redelivery would try to
                # insert the previous attempt again.
                "attempt": int(definition["attempt"]),
            },
        )
        self.repository.create_delegation(request, step_run_id=definition["step_run_id"])
        agent = self.agents.get(request.agent_id)
        if agent is None:
            raise SupervisorError(f"specialized agent is not implemented: {request.agent_id}")
        try:
            resolved_calls = [
                call.model_copy(update={"params": self._resolve_params(run_id, call.params)})
                for call in calls
            ]
            result = await agent.run(request, resolved_calls, context)
        except Exception as exc:
            self.repository.complete_delegation(
                request.delegation_id,
                {"status": "failed", "warnings": [str(exc)]},
                status="failed",
                error_code="DELEGATION_FAILED",
                error_message=str(exc),
            )
            self.repository.set_step_status(
                run_id,
                step_key,
                "failed",
                error_code="DELEGATION_FAILED",
                error_message=str(exc),
            )
            self.repository.record_event(
                run_id,
                "mission.delegation.failed",
                {"delegation_id": request.delegation_id, "step_id": step_key},
            )
            raise
        self.repository.complete_delegation(
            request.delegation_id,
            result.model_dump(mode="json"),
            status=result.status,
        )
        self._persist_result(run_id, step_key, request, result)
        self.cost_ledger.append(
            run_id,
            agent_id=request.agent_id,
            tool_calls=int(result.cost.get("tool_calls", len(calls))),
            workflow_runs=1 if request.agent_id == "gis_agent" else 0,
            mcp_executions=1 if request.agent_id == "mcp_agent" else 0,
            report_runs=1 if request.agent_id == "report_agent" else 0,
            duration_ms=result.duration_ms,
            step_run_id=definition["step_run_id"],
            delegation_id=request.delegation_id,
        )
        if result.status == "completed" and result.missing_information:
            self.repository.set_step_status(
                run_id,
                step_key,
                "waiting_user",
                output=result.model_dump(mode="json"),
                error_code="MISSING_EVIDENCE",
                error_message="; ".join(result.missing_information),
            )
            event_type = "mission.step.waiting_user"
        elif result.status == "completed":
            self.repository.complete_step(run_id, step_key, result.model_dump(mode="json"))
            event_type = "mission.delegation.completed"
        elif result.status == "waiting_user":
            self.repository.set_step_status(
                run_id, step_key, "waiting_user", output=result.model_dump()
            )
            event_type = "mission.step.waiting_user"
        elif result.status == "cancelled":
            self.repository.set_step_status(
                run_id, step_key, "cancelled", output=result.model_dump()
            )
            event_type = "mission.cancelled"
        elif result.status == "waiting_dependency":
            self.repository.set_step_status(
                run_id, step_key, "waiting_dependency", output=result.model_dump()
            )
            event_type = "mission.step.waiting_dependency"
        else:
            self.repository.set_step_status(run_id, step_key, "failed", output=result.model_dump())
            event_type = "mission.delegation.failed"
        self.repository.record_event(
            run_id,
            event_type,
            {
                "delegation_id": request.delegation_id,
                "step_id": step_key,
                "status": result.status,
            },
        )
        return result

    def _resolve_step_dependencies(self, definition: dict[str, Any]):
        """Gate real PostgreSQL Mission GIS steps before child execution."""

        if not self.repository.database_url.startswith("postgresql"):
            # SQLite is intentionally test-only and has no production Worker
            # capability registry to consult.
            return None
        required = list(definition.get("evidence_policy", {}).get("required_capabilities", []))
        if not required and definition.get("step_type") == "gis":
            # The ordinary GIS contract is backed by the GeoPandas/Rasterio
            # worker. Native QGIS steps must declare qgis_native_buffer
            # explicitly, so an optional API-process GDAL import cannot block
            # a healthy GIS worker route.
            required = ["rasterio", "geopandas"]
        if not required:
            return None
        snapshot = self.capability_registry.probe_for_dispatch(set(required))
        return RuntimeDependencyResolver(snapshot).resolve(required)

    def _budget_runtime(self, run_id: str) -> MissionBudgetRuntime:
        snapshot = self.repository.get_run_snapshot(run_id)
        if snapshot is None:
            raise SupervisorError(f"Mission run not found: {run_id}")
        policy = MissionBudgetPolicy.model_validate(
            snapshot["mission"].get("metadata", {}).get("budget", {})
        )
        totals = self.cost_ledger.totals(run_id)
        usage = MissionBudgetUsage(
            tool_calls=totals.get("tool_calls", 0),
            workflow_runs=totals.get("workflow_runs", 0),
            mcp_calls=totals.get("mcp_calls", 0),
            report_runs=totals.get("report_runs", 0),
            duration_seconds=totals.get("duration_ms", 0) // 1000,
        )
        return MissionBudgetRuntime(policy, usage)

    def _require_permission(
        self,
        run_id: str,
        context: ToolContext,
        permission_snapshot: dict[str, Any],
        definition: dict[str, Any],
        calls: list[AgentToolCall],
    ) -> None:
        planned = PermissionSnapshot.model_validate(
            {
                **permission_snapshot,
                "user_id": permission_snapshot.get("user_id") or context.user_id or "unknown",
                "project_id": context.project_id,
            }
        )
        current_payload = permission_snapshot.get("current")
        current = PermissionSnapshot.model_validate(
            {
                **(current_payload if isinstance(current_payload, dict) else planned.model_dump()),
                "user_id": (current_payload or {}).get("user_id", planned.user_id)
                if isinstance(current_payload, dict)
                else planned.user_id,
                "project_id": (current_payload or {}).get("project_id", planned.project_id)
                if isinstance(current_payload, dict)
                else planned.project_id,
            }
        )
        policy = self.agent_registry.get(definition["agent_id"])
        mission_policy = {"allowed_tool_ids": definition["allowed_tools"]}
        for call in calls:
            self.permission_propagator.require_current(planned, current, call.tool_id)
            tool = self.tool_registry.get(call.tool_id).definition
            if not self.permission_propagator.allows(
                current,
                mission_policy,
                policy.model_dump(),
                call.tool_id,
                tool_definition=tool,
            ):
                self.repository.record_event(
                    run_id,
                    "mission.permission.denied",
                    {"step_run_id": definition["step_run_id"], "tool_id": call.tool_id},
                )
                raise SupervisorError(f"permission denied for Tool: {call.tool_id}")

    def _persist_result(
        self,
        run_id: str,
        step_key: str,
        request: DelegationRequest,
        result: DelegationResult,
    ) -> None:
        project_id = request.project_id
        context = SharedMissionContext(project_id=project_id, mission_run_id=run_id)
        delegation_ref = ContextRef(
            ref_type="delegation_result",
            ref_id=request.delegation_id,
            project_id=project_id,
            mission_run_id=run_id,
        )
        context.add_structured(
            "fact",
            f"step.{step_key}.result",
            result.model_dump(mode="json"),
            delegation_ref,
            summary=result.summary,
        )
        source_refs: list[ContextRef] = []
        for raw_ref in result.evidence_refs:
            if ":" not in raw_ref:
                continue
            raw_type, source_id = raw_ref.split(":", 1)
            source_type = {
                "data_query": "data_query",
                "rag_citation": "rag_citation",
                "workflow_run": "workflow_artifact",
                "mcp_execution": "mcp_execution",
                "report_artifact": "report_artifact",
            }.get(raw_type)
            if source_type is None:
                continue
            evidence_ref = EvidenceRef(
                source_type=source_type,
                source_id=source_id,
                project_id=project_id,
                mission_run_id=run_id,
            )
            self.evidence_registry.save_evidence(
                run_id,
                evidence_ref,
                summary=result.summary,
            )
            context_ref = ContextRef(
                ref_type=source_type,
                ref_id=source_id,
                project_id=project_id,
                mission_run_id=run_id,
            )
            source_refs.append(context_ref)
            context.add_structured(
                self._context_type(source_type),
                f"{step_key}.{source_type}.{source_id}",
                {"facts": result.facts, "evidence_ref": evidence_ref.model_dump(mode="json")},
                context_ref,
                summary=result.summary,
            )
        fact_ref = source_refs[0] if source_refs else delegation_ref
        for fact_key, fact_value in result.facts.items():
            context.add_fact(f"{step_key}.fact.{fact_key}", fact_value, fact_ref)
        self.context_repository.save(context)

    def _resolve_params(self, run_id: str, value: Any) -> Any:
        if isinstance(value, dict):
            return {key: self._resolve_params(run_id, item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._resolve_params(run_id, item) for item in value]
        if not isinstance(value, str) or not value.startswith("$step."):
            return value
        parts = value[1:].split(".")
        if len(parts) < 4 or parts[2] != "result":
            raise SupervisorError(f"invalid structured ContextRef expression: {value}")
        key = ".".join(parts[:3])
        items = self.context_repository.list(
            run_id,
            project_id=self.repository.get_run_snapshot(run_id)["mission"]["project_id"],
        )
        matches = {item.key: item.value for item in items}
        current: Any = matches.get(key)
        if current is None:
            raise SupervisorError(f"structured ContextRef not found: {value}")
        for part in parts[3:]:
            if not isinstance(current, dict) or part not in current:
                raise SupervisorError(f"structured ContextRef path not found: {value}")
            current = current[part]
        return current

    @staticmethod
    def _context_type(source_type: str) -> str:
        return {
            "data_query": "data_result",
            "rag_citation": "citation",
            "workflow_artifact": "workflow_artifact",
            "mcp_execution": "mcp_result",
            "report_artifact": "report_artifact",
        }[source_type]
