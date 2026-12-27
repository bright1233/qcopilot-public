from __future__ import annotations

from typing import Any

from app.agent.planner.plan_schema import TaskPlan
from app.core.config import Settings, get_settings
from app.mission.agents import AgentRegistry
from app.mission.plan import MissionPlan, MissionStep
from app.mission.runtime import MissionRepository
from app.mission.specialized import AgentToolCall
from app.mission.supervisor import MissionSupervisor
from app.tools.registry import ToolRegistry, build_default_registry


class CopilotMissionDispatchError(ValueError):
    """Raised when a Copilot task cannot cross the Mission boundary safely."""


class CopilotMissionAdapter:
    """Convert an approved Copilot TaskPlan into a durable Mission run.

    The adapter is deliberately small: it does not invent a plan and it does
    not execute tools inline.  It only converts already validated steps,
    persists the Mission, and publishes one idempotent Mission worker job.
    """

    _AGENT_BY_TOOL_PREFIX = (
        ("data.", "data_agent"),
        ("rag.", "knowledge_agent"),
        ("workflow.", "gis_agent"),
        ("report.", "report_agent"),
        ("mcp.", "mcp_agent"),
    )

    def __init__(
        self,
        repository: MissionRepository,
        *,
        settings: Settings | None = None,
        registry: ToolRegistry | None = None,
        agents: AgentRegistry | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or get_settings()
        self.registry = registry or build_default_registry(settings=self.settings)
        self.agents = agents or AgentRegistry.default()
        self.supervisor = MissionSupervisor(
            repository, self.registry, self.agents, settings=self.settings
        )

    def dispatch(
        self,
        *,
        task_id: str,
        plan: TaskPlan,
        project_id: str,
        user_id: str | None,
        permissions: list[str],
        conversation_id: str | None = None,
        selected_layers: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        permission_set = {str(item) for item in permissions if str(item)}
        if not permission_set.intersection({"*", "mission.execute", "mission.manage"}):
            raise CopilotMissionDispatchError(
                "跨域任务需要 mission.execute 或 mission.manage 权限。"
            )

        mission_steps: list[MissionStep] = []
        calls_by_step: dict[str, list[AgentToolCall]] = {}
        previous_ids: list[str] = []
        requires_confirmation = False
        for step in plan.steps:
            tool_id = str(step.tool_name or "")
            if tool_id == "system.final_answer":
                continue
            agent_id = self._agent_for_tool(tool_id)
            if not agent_id:
                raise CopilotMissionDispatchError(f"工具不能进入 Mission：{tool_id}")
            definition = self.registry.get(tool_id).definition
            params = dict(step.inputs)
            params.setdefault("project_id", project_id)
            if tool_id.startswith("workflow.") and selected_layers is not None:
                params["selected_layers"] = list(selected_layers)
            mission_step = MissionStep(
                step_id=step.id,
                step_type=self._step_type(agent_id),
                agent_id=agent_id,
                goal=step.description or step.action or tool_id,
                dependencies=[item for item in step.depends_on if item in previous_ids],
                allowed_tools=[tool_id],
                output_contract={"type": "object", "required": ["facts"]},
                evidence_policy={"required": True},
                budget={"max_tool_calls": 1},
                confirmation_policy={"required": bool(step.requires_confirmation)},
            )
            mission_steps.append(mission_step)
            calls_by_step[step.id] = [
                AgentToolCall(
                    tool_id=tool_id,
                    params=params,
                    confirmed=True,
                )
            ]
            requires_confirmation = requires_confirmation or bool(
                step.requires_confirmation or definition.requires_confirmation
            )
            previous_ids.append(step.id)

        if not mission_steps:
            raise CopilotMissionDispatchError("TaskPlan 没有可委派的领域步骤。")

        mission_id = f"mission_{task_id}"
        run_id = f"mission_run_{task_id}"
        mission_plan = MissionPlan(
            mission_goal=plan.goal,
            project_id=project_id,
            steps=mission_steps,
            budget={"max_tool_calls": max(1, len(mission_steps) + 2)},
            confirmation_policy={"required": requires_confirmation},
            metadata={
                "source": "copilot",
                "copilot_task_id": task_id,
                "copilot_conversation_id": conversation_id,
                "plan_id": plan.plan_id,
            },
        )
        self.supervisor.submit(
            mission_plan,
            mission_id=mission_id,
            run_id=run_id,
            title=plan.summary[:255] or "Copilot 跨域任务",
            owner_user_id=user_id,
            conversation_id=conversation_id,
        )
        snapshot = self._permission_snapshot(
            project_id=project_id, user_id=user_id, permissions=permission_set
        )
        context = {
            "project_id": project_id,
            "user_id": user_id or "system",
            "task_id": task_id,
            "source": "copilot",
        }
        outbox_id = self.repository.enqueue_runtime(
            run_id,
            payload={
                "run_id": run_id,
                "calls_by_step": {
                    key: [item.model_dump(mode="json") for item in values]
                    for key, values in calls_by_step.items()
                },
                "context": context,
                "permission_snapshot": snapshot,
                "input_refs_by_step": {},
            },
            queue=self.settings.celery_default_queue,
            topic="qcopilot.mission.schedule",
            idempotency_key=f"mission.copilot:{task_id}:{plan.plan_id}",
        )
        return {
            "mission_id": mission_id,
            "run_id": run_id,
            "outbox_id": outbox_id,
            "status": "queued",
            "step_ids": [item.step_id for item in mission_steps],
        }

    @classmethod
    def _agent_for_tool(cls, tool_id: str) -> str | None:
        for prefix, agent_id in cls._AGENT_BY_TOOL_PREFIX:
            if tool_id.startswith(prefix):
                return agent_id
        return None

    @staticmethod
    def _step_type(agent_id: str) -> str:
        return {
            "data_agent": "data",
            "knowledge_agent": "knowledge",
            "gis_agent": "gis",
            "report_agent": "report",
            "mcp_agent": "mcp",
        }[agent_id]

    def _permission_snapshot(
        self, *, project_id: str, user_id: str | None, permissions: set[str]
    ) -> dict[str, Any]:
        allowed: list[str] = []
        for definition in self.registry.list(enabled_only=True):
            required = set(definition.permissions)
            if required and "*" not in permissions and not required.intersection(permissions):
                continue
            allowed.append(definition.name)
        return {
            "user_id": user_id or "system",
            "project_id": project_id,
            "permissions": sorted(permissions),
            "allowed_tool_ids": sorted(allowed),
            "permission_version": "copilot-adapter-v1",
        }
