from __future__ import annotations

from app.agent.router.route_rules import fallback_route
from app.agent.router.route_schema import CopilotMode, RouteDecision, RouteResult
from app.mission.resolver import MissionResolution, MissionResolver


class SupervisorRouter:
    """Convert intent recognition into an explicit execution decision."""

    VERSION = "route-policy-v1"

    _MODE_DOMAIN: dict[CopilotMode, tuple[str, str]] = {
        "chat": ("direct_tool", "direct"),
        "query": ("data_query", "agent_team"),
        "rag": ("rag", "agent_team"),
        "workflow": ("gis_workflow", "plan_and_execute"),
        "report": ("report", "plan_and_execute"),
        "mcp": ("mcp", "direct"),
        "auto": ("direct_tool", "direct"),
    }
    _INTENT_DOMAIN: dict[str, tuple[str, str]] = {
        "general_chat": ("direct_tool", "direct"),
        "data_query": ("data_query", "agent_team"),
        "knowledge_rag": ("rag", "agent_team"),
        "workflow": ("gis_workflow", "plan_and_execute"),
        "report": ("report", "plan_and_execute"),
        "mcp": ("mcp", "direct"),
        "file_analysis": ("data_query", "agent_team"),
    }

    @classmethod
    def decide(
        cls,
        result: RouteResult,
        *,
        effective_mode: CopilotMode = "auto",
        message: str | None = None,
        mission_resolution: MissionResolution | None = None,
    ) -> RouteDecision:
        # MissionResolver is the single source of truth for cross-capability
        # escalation.  It is deterministic even when an older caller only
        # supplies a RouteResult, so the router never maintains a second
        # Mission classification rule.
        resolution = mission_resolution
        if resolution is None and effective_mode == "auto":
            resolution = MissionResolver().resolve(message or "", route=result)
        if result.needs_user_clarification or result.confidence < 0.45:
            return RouteDecision(
                domain="clarification", execution_mode="clarification",
                confidence=result.confidence, needs_user_clarification=True,
                clarification_question=result.clarification_question,
                reason_codes=["clarification_required"],
                policy_version=cls.VERSION, route_version=cls.VERSION,
            )
        if effective_mode != "auto":
            # An explicit chat selection must not silently send a GIS request
            # to the direct chat tool.  Keep the user's mode authoritative,
            # but stop early with a clear correction so the next submission
            # enters the GIS Plan-and-Execute path.
            if effective_mode == "chat" and message:
                detected = fallback_route(message)
                if detected.intent in {"workflow", "mixed"} or "workflow" in detected.candidate_capabilities:
                    return RouteDecision(
                        domain="clarification",
                        execution_mode="clarification",
                        confidence=detected.confidence,
                        needs_user_clarification=True,
                        clarification_question=(
                            "检测到这是 GIS 空间分析任务，请切换到“工作流规划”模式后重新提交。"
                        ),
                        reason_codes=[
                            "explicit_mode_conflict",
                            "workflow_requires_workflow_mode",
                        ],
                        policy_version=cls.VERSION,
                        route_version=cls.VERSION,
                    )
            domain, execution_mode = cls._MODE_DOMAIN[effective_mode]
            reason_codes = ["explicit_mode"]
        elif resolution and resolution.classification == "mission":
            domain, execution_mode = "mission_async", "async_worker"
            reason_codes = ["mission_resolver", "mission_supervisor"]
        else:
            domain, execution_mode = cls._INTENT_DOMAIN.get(
                result.intent, ("direct_tool", "direct")
            )
            reason_codes = [f"intent:{result.intent}"]
        if result.requires_planning and execution_mode == "direct":
            execution_mode = "plan_and_execute"
            reason_codes.append("planning_required")
        if domain in {"gis_workflow", "report"}:
            reason_codes.append("domain_orchestrator")
        return RouteDecision(
            domain=domain, execution_mode=execution_mode, confidence=result.confidence,
            requires_confirmation=result.requires_planning, reason_codes=reason_codes,
            mission_required=execution_mode == "async_worker",
            domain_run_type="mission" if execution_mode == "async_worker" else "inline",
            policy_version=cls.VERSION, route_version=cls.VERSION,
        )
