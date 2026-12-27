"""Dispatch validated Copilot plan steps to policy-scoped domain Agents."""

from __future__ import annotations

import hashlib
from typing import Any

from app.agent.contracts import AgentBudget, AgentContext
from app.agent.langchain_runtime import LangChainToolAgent
from app.core.config import Settings, get_settings
from app.llm.gateway import LLMGateway
from app.memory.context import MemoryContextLoader
from app.mission.agents import AgentRegistry
from app.tools.executor import ToolExecutor
from app.tools.registry import ToolRegistry
from app.tools.schemas import ToolContext, ToolError, ToolResult


class LangChainDomainTeamDispatcher:
    """Run a single assigned tool through its LangChain domain Agent."""

    def __init__(
        self,
        *,
        gateway: LLMGateway,
        registry: ToolRegistry,
        agent_registry: AgentRegistry | None = None,
        executor: ToolExecutor | None = None,
        settings: Settings | None = None,
        memory_loader: MemoryContextLoader | None = None,
    ) -> None:
        self.gateway = gateway
        self.registry = registry
        self.agent_registry = agent_registry or AgentRegistry.default()
        self.executor = executor or ToolExecutor(registry)
        self.settings = settings or get_settings()
        self.memory_loader = memory_loader or MemoryContextLoader(settings=self.settings)

    async def execute_step(
        self,
        *,
        tool_id: str,
        description: str,
        params: dict[str, Any],
        tool_context: ToolContext,
        mode: str,
        confirmed: bool,
    ) -> ToolResult:
        agent_id = self._agent_for_tool(tool_id)
        if agent_id is None:
            return await self.executor.execute(
                tool_id,
                params,
                tool_context,
                mode=mode,
                confirmed=confirmed,
            )
        try:
            registration = self.registry.get(tool_id)
            policy = self.agent_registry.get(agent_id)
        except (KeyError, ValueError) as exc:
            return self._failure(tool_id, "AGENT_POLICY_INVALID", str(exc))

        if not policy.allows_tool(
            tool_id,
            tags=set(registration.definition.tags) | {registration.definition.category},
        ):
            return self._failure(
                tool_id,
                "AGENT_TOOL_FORBIDDEN",
                f"{agent_id} is not authorized to use {tool_id}",
            )

        duration = min(policy.max_duration_seconds, self.settings.agent_timeout_seconds)
        raw_memory_refs = tuple(
            item
            for item in list(tool_context.metadata.get("memory_refs", []))
            if isinstance(item, dict)
        )
        memory_refs, memory_digest, fresh_memory_context = self.memory_loader.resolve_references(
            project_id=str(tool_context.project_id or ""),
            user_id=tool_context.user_id,
            conversation_id=tool_context.conversation_id,
            permissions=list(tool_context.permissions),
            references=raw_memory_refs,
        )
        context = AgentContext(
            run_id=tool_context.task_id,
            agent_run_id=f"{tool_context.task_id[:68]}:{(tool_context.step_id or 'step')[:20]}",
            agent_id=agent_id,
            task_id=tool_context.task_id,
            project_id=str(tool_context.project_id or ""),
            user_id=tool_context.user_id,
            conversation_id=tool_context.conversation_id,
            trace_id=f"{tool_context.task_id}:{tool_context.step_id or tool_id}",
            allowed_tool_ids=(tool_id,),
            permission_snapshot={
                "project_id": tool_context.project_id,
                "permissions": list(tool_context.permissions),
            },
            memory_refs=tuple(memory_refs),
            memory_context=fresh_memory_context,
            memory_digest=memory_digest or None,
            memory_policy_version=str(
                tool_context.metadata.get("memory_policy_version") or "memory-policy-v1"
            ),
            budget=AgentBudget(
                max_llm_calls=8,
                max_input_tokens=40_000,
                max_memory_tokens=self.settings.memory_max_tokens,
                max_output_tokens=policy.model_policy.max_tokens,
                max_tool_calls=1,
                max_retries=0,
                max_duration_seconds=max(1, duration),
            ),
            confirmed=confirmed,
            metadata={
                key: value
                for key, value in {**tool_context.metadata, "mode": mode}.items()
                if key != "memory_context"
            },
        )
        agent = LangChainToolAgent(
            context=context,
            policy=policy,
            gateway=self.gateway,
            registry=self.registry,
            executor=self.executor,
            system_prompt=(
                f"你是 QCopilot 的 {agent_id}。根据任务说明执行已审核的单个业务工具，"
                "只能调用本轮提供的工具一次，并且必须保持已批准参数不变。"
                "读取工具结果后，以结构化字段总结，不得补造事实。"
            ),
            llm_role=self._llm_role(agent_id),
            expected_tool_params={tool_id: params},
        )
        try:
            result = await agent.run(
                {
                    "task": description,
                    "approved_tool": tool_id,
                    "approved_parameters": params,
                }
            )
        except Exception as exc:
            return self._failure(
                tool_id,
                "LANGCHAIN_AGENT_FAILED",
                f"{type(exc).__name__}: Agent execution did not complete",
            )
        if result.status != "completed" or not agent.tool_results:
            return self._failure(
                tool_id,
                "LANGCHAIN_AGENT_NO_TOOL_RESULT",
                "LangChain Agent did not execute the approved tool",
            )
        if len(agent.tool_results) != 1:
            return self._failure(
                tool_id,
                "LANGCHAIN_AGENT_TOOL_COUNT_INVALID",
                "LangChain Agent must execute exactly one approved tool",
            )
        return agent.tool_results[0]

    @staticmethod
    def _agent_for_tool(tool_id: str) -> str | None:
        if tool_id.startswith("data."):
            return "data_agent"
        if tool_id.startswith("rag."):
            return "knowledge_agent"
        if tool_id.startswith("workflow."):
            return "gis_agent"
        if tool_id.startswith("report."):
            return "report_agent"
        if tool_id.startswith("mcp."):
            return "mcp_agent"
        return None

    @staticmethod
    def is_enabled_for(
        *,
        project_id: str | None,
        user_id: str | None,
        task_id: str,
    ) -> bool:
        """Stable project/user cohort assignment for gradual runtime rollout."""

        percentage = get_settings().agent_rollout_percentage
        if percentage <= 0:
            return False
        if percentage >= 100:
            return True
        cohort_key = f"{project_id or ''}|{user_id or task_id}"
        bucket = int(hashlib.sha256(cohort_key.encode("utf-8")).hexdigest()[:8], 16) % 100
        return bucket < percentage

    @staticmethod
    def _llm_role(agent_id: str) -> str:
        if agent_id == "report_agent":
            return "report_section_writer"
        return "tool_reasoner"

    @staticmethod
    def _failure(tool_id: str, code: str, message: str) -> ToolResult:
        return ToolResult(
            success=False,
            tool_name=tool_id,
            result_type="error",
            error=ToolError(code=code, message=message[:1000]),
        )


__all__ = ["LangChainDomainTeamDispatcher"]
