"""LangGraph team for the deterministic, schema-grounded query planning chain."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agent.local_state import LocalStateManager
from app.data_query.guard import PermissionContext, SQLGuard
from app.data_query.intent import QueryIntent, QueryIntentParser
from app.data_query.nl2sql import NL2SQLGenerator
from app.data_query.plan import DataQueryPlan, QueryPlanningError, ResolvedFilter
from app.data_query.planner import DataQueryPlanner
from app.data_query.resolver import DataSourceResolver, ResolvedDataContext
from app.data_query.sql import SQLCandidate


class QueryTeamState(TypedDict, total=False):
    request: Any
    intent: QueryIntent
    resolved: ResolvedDataContext
    plan: DataQueryPlan
    candidate: SQLCandidate
    # Bounded domain-local state. The Copilot graph receives only the final
    # structured result, while this namespace can be checkpointed independently
    # when the query subgraph is resumed.
    local_state: dict[str, dict[str, Any]]
    result: dict[str, Any]


PlanValidator = Callable[
    [DataQueryPlan, ResolvedDataContext, str | None, list[str] | None], list[str]
]
PermissionFactory = Callable[[Any, ResolvedDataContext], PermissionContext]


class DataQueryAgentTeam:
    """Intent → Schema → Plan → deterministic SQL → SQLGlot gate.

    The specialist nodes deliberately reuse the existing, tested query domain
    services. LangGraph owns control flow; it does not let an LLM write or run
    SQL. A confirmed plan is still rebuilt and guarded again at execution time.
    """

    def __init__(
        self,
        *,
        parser: QueryIntentParser,
        resolver: DataSourceResolver,
        planner: DataQueryPlanner,
        generator: NL2SQLGenerator,
        guard: SQLGuard,
        validate_plan: PlanValidator,
        permission_for: PermissionFactory,
    ) -> None:
        self.parser = parser
        self.resolver = resolver
        self.planner = planner
        self.generator = generator
        self.guard = guard
        self.validate_plan = validate_plan
        self.permission_for = permission_for
        self.graph = self._build_graph()

    def prepare(self, request: Any) -> dict[str, Any]:
        state = self.graph.invoke({"request": request})
        return state["result"]

    def _build_graph(self):
        def commit_local(state: QueryTeamState, patch: dict[str, Any]) -> dict[str, dict[str, Any]]:
            holder = {"agent_local": dict(state.get("local_state", {}))}
            current = LocalStateManager.read(holder, "query")
            LocalStateManager.commit(
                holder,
                "query",
                patch,
                expected_version=int(current.get("version", 0) or 0),
            )
            return holder["agent_local"]

        def intent_agent(state: QueryTeamState) -> dict[str, Any]:
            request = state["request"]
            intent = self.parser.parse(request.message, project_id=request.project_id)
            return {
                "intent": intent,
                "local_state": commit_local(
                    state,
                    {
                        "phase": "intent",
                        "query_type": intent.query_type,
                        "project_id": request.project_id,
                    },
                ),
            }

        def schema_recall_agent(state: QueryTeamState) -> dict[str, Any]:
            request = state["request"]
            intent = state["intent"]
            resolved = self.resolver.resolve(
                intent,
                data_source_id=request.data_source_id,
                selected_layers=request.selected_layers,
                visible_layers=request.visible_layers,
                current_map_extent=request.map_extent or request.metadata.get("map_extent"),
                permission_context={
                    **request.metadata,
                    "project_id": request.project_id,
                    "permissions": request.permissions,
                },
            )
            if resolved.ambiguity:
                return {
                    "resolved": resolved,
                    "local_state": commit_local(
                        state,
                        {
                            "phase": "schema",
                            "candidate_layer_count": len(resolved.candidate_layers),
                            "ambiguity": True,
                        },
                    ),
                    "result": self._waiting_for_schema(request, intent, resolved),
                }
            return {
                "resolved": resolved,
                "local_state": commit_local(
                    state,
                    {
                        "phase": "schema",
                        "candidate_layer_count": len(resolved.candidate_layers),
                        "resolved_data_source": resolved.data_source_id,
                        "table_count": len(resolved.tables),
                    },
                ),
            }

        def planning_agent(state: QueryTeamState) -> dict[str, Any]:
            request = state["request"]
            intent = state["intent"]
            resolved = state["resolved"]
            try:
                generated_plan = self.planner.plan(intent, resolved)
                plan = request.plan_override or generated_plan
                # Project scope is a server-owned part of a query plan.  A UI
                # may edit projections, filters and limits, but it cannot
                # remove or replace the mandatory project predicates.
                plan = self._with_server_project_scope(
                    plan,
                    project_id=request.project_id,
                    resolved=resolved,
                )
                override_errors = self.validate_plan(
                    plan, resolved, request.project_id, request.permissions
                )
                if override_errors:
                    return {
                        "local_state": commit_local(
                            state,
                            {
                                "phase": "plan",
                                "plan_override": True,
                                "validation_errors": len(override_errors),
                            },
                        ),
                        "result": {
                            "status": "waiting_user",
                            "message": request.message,
                            "question": "；".join(override_errors),
                            "requires_confirmation": True,
                            "query_type": intent.query_type,
                            "intent": intent.model_dump(mode="json"),
                            "resolved": resolved.model_dump(mode="json"),
                            "plan": plan.model_dump(mode="json"),
                            "plan_errors": override_errors,
                        }
                    }
            except (QueryPlanningError, ValueError) as exc:
                return {
                    "local_state": commit_local(
                        state, {"phase": "plan", "error": type(exc).__name__}
                    ),
                    "result": self._planning_error(request, intent, resolved, exc),
                }
            return {
                "plan": plan,
                "local_state": commit_local(
                    state,
                    {
                        "phase": "plan",
                        "filter_count": len(plan.filters),
                        "join_count": len(plan.joins),
                    },
                ),
            }

        def sql_builder_agent(state: QueryTeamState) -> dict[str, Any]:
            request = state["request"]
            intent = state["intent"]
            resolved = state["resolved"]
            plan = state["plan"]
            try:
                candidate = self.generator.generate(plan, resolved)
                self.guard.validate(
                    candidate,
                    permission=self.permission_for(request, resolved),
                    data_source_id=resolved.data_source_id or "",
                )
            except (QueryPlanningError, ValueError) as exc:
                return {
                    "local_state": commit_local(
                        state, {"phase": "sql_guard", "error": type(exc).__name__}
                    ),
                    "result": self._planning_error(request, intent, resolved, exc),
                }
            plan_payload = {
                "plan": plan.model_dump(mode="json"),
                "sql": {
                    "sql": candidate.sql,
                    "params": candidate.params,
                    "referenced_tables": candidate.referenced_tables,
                    "referenced_columns": candidate.referenced_columns,
                    "generated_by": candidate.generated_by,
                },
            }
            plan_hash = hashlib.sha256(
                json.dumps(
                    plan_payload,
                    ensure_ascii=False,
                    sort_keys=True,
                    default=str,
                ).encode("utf-8")
            ).hexdigest()[:32]
            return {
                "candidate": candidate,
                "local_state": commit_local(
                    state,
                    {
                        "phase": "sql_guard",
                        "sql_hash": plan_hash,
                        "referenced_table_count": len(candidate.referenced_tables),
                        "referenced_column_count": len(candidate.referenced_columns),
                    },
                ),
                "result": {
                    "status": "ready",
                    "message": request.message,
                    "query_type": intent.query_type,
                    "intent": intent.model_dump(mode="json"),
                    "resolved": resolved.model_dump(mode="json"),
                    "plan": plan.model_dump(mode="json"),
                    "plan_hash": plan_hash,
                    "sql": plan_payload["sql"],
                },
            }

        graph = StateGraph(QueryTeamState)
        graph.add_node("intent_agent", intent_agent)
        graph.add_node("schema_recall_agent", schema_recall_agent)
        graph.add_node("query_plan_agent", planning_agent)
        graph.add_node("deterministic_sql_builder", sql_builder_agent)
        graph.add_edge(START, "intent_agent")
        graph.add_edge("intent_agent", "schema_recall_agent")
        graph.add_conditional_edges(
            "schema_recall_agent",
            lambda state: "finish" if state.get("result") else "plan",
            {"finish": END, "plan": "query_plan_agent"},
        )
        graph.add_conditional_edges(
            "query_plan_agent",
            lambda state: "finish" if state.get("result") else "build_sql",
            {"finish": END, "build_sql": "deterministic_sql_builder"},
        )
        graph.add_edge("deterministic_sql_builder", END)
        return graph.compile()

    @staticmethod
    def _with_server_project_scope(
        plan: DataQueryPlan,
        *,
        project_id: str | None,
        resolved: ResolvedDataContext,
    ) -> DataQueryPlan:
        """Normalize tenant filters after every generated or edited plan.

        Project predicates are security context, rather than user-editable
        query criteria.  Existing predicates for scoped tables are removed and
        replaced with canonical equality predicates.  This keeps the preview
        hash and final execution aligned while preventing a plan override from
        widening the tenant scope.
        """

        if not project_id:
            return plan
        scoped_tables = {plan.base_table}
        if plan.spatial_plan and plan.spatial_plan.source_table:
            scoped_tables.add(plan.spatial_plan.source_table)
        if plan.spatial_plan and plan.spatial_plan.target_table:
            scoped_tables.add(plan.spatial_plan.target_table)
        scoped_tables.update(item.table for item in plan.joins)
        filters = [
            item
            for item in plan.filters
            if not (item.table in scoped_tables and item.column == "project_id")
        ]
        filters.extend(
            ResolvedFilter(
                table=table_name,
                column="project_id",
                operator="eq",
                value=project_id,
            )
            for table_name in sorted(scoped_tables)
            if any(
                table.table == table_name
                and any(column.column == "project_id" for column in table.columns)
                for table in resolved.tables
            )
        )
        return plan.model_copy(update={"filters": filters})

    @staticmethod
    def _waiting_for_schema(request: Any, intent: QueryIntent, resolved: ResolvedDataContext):
        return {
            "status": "waiting_user",
            "message": request.message,
            "question": resolved.ambiguity_reason or "请补充查询范围或图层。",
            "candidate_layers": resolved.candidate_layers,
            "query_type": intent.query_type,
            "intent": intent.model_dump(mode="json"),
            "resolved": resolved.model_dump(mode="json"),
        }

    @staticmethod
    def _planning_error(
        request: Any,
        intent: QueryIntent,
        resolved: ResolvedDataContext,
        error: Exception,
    ) -> dict[str, Any]:
        return {
            "status": "waiting_user",
            "message": request.message,
            "question": str(error),
            "candidate_layers": resolved.candidate_layers,
            "query_type": intent.query_type,
            "intent": intent.model_dump(mode="json"),
            "resolved": resolved.model_dump(mode="json"),
        }


__all__ = ["DataQueryAgentTeam", "QueryTeamState"]
