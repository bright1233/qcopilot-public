from __future__ import annotations

import asyncio
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings, get_settings
from app.mission.agents import AgentRegistry
from app.mission.delegation import (
    DelegationContractError,
    DelegationRequest,
    DelegationResult,
    DelegationValidator,
)
from app.tools.executor import ToolExecutor
from app.tools.registry import ToolRegistry
from app.tools.schemas import ToolContext, ToolResult


class SpecializedAgentError(ValueError):
    """Raised when a specialized Agent would leave its approved contract."""


class AgentToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_id: str = Field(min_length=1, max_length=255)
    params: dict[str, Any] = Field(default_factory=dict)
    confirmed: bool = False
    confirmation_id: str | None = Field(default=None, max_length=96)


class _SpecializedAgent:
    agent_id: str

    def __init__(
        self,
        tool_registry: ToolRegistry,
        agent_registry: AgentRegistry,
        executor: ToolExecutor,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.tool_registry = tool_registry
        self.agent_registry = agent_registry
        self.executor = executor
        self.settings = settings or get_settings()
        self.validator = DelegationValidator(tool_registry, agent_registry)

    async def run(
        self,
        request: DelegationRequest,
        calls: list[AgentToolCall],
        context: ToolContext,
    ) -> DelegationResult:
        if request.agent_id != self.agent_id:
            raise SpecializedAgentError(
                f"delegation agent mismatch: expected {self.agent_id}, got {request.agent_id}"
            )
        try:
            self.validator.require_valid(request)
        except DelegationContractError as exc:
            raise SpecializedAgentError(str(exc)) from exc
        if len(calls) > int(request.budget.get("max_tool_calls", len(calls))):
            raise SpecializedAgentError("delegation exceeds its tool budget")
        results: list[ToolResult] = []
        for call in calls:
            if call.tool_id not in request.allowed_tool_ids:
                raise SpecializedAgentError(f"Tool is outside Delegation scope: {call.tool_id}")
            if call.tool_id not in self.tool_registry.list_ids():
                raise SpecializedAgentError(f"Tool is not in the existing registry: {call.tool_id}")
            previous_confirmation_id = context.metadata.get("confirmation_id")
            if call.confirmation_id:
                context.metadata["confirmation_id"] = call.confirmation_id
            try:
                result = await self.executor.execute(
                    call.tool_id,
                    call.params,
                    context,
                    mode="auto",
                    confirmed=call.confirmed,
                )
            finally:
                if previous_confirmation_id is None:
                    context.metadata.pop("confirmation_id", None)
                else:
                    context.metadata["confirmation_id"] = previous_confirmation_id
            results.append(result)
            if not result.success:
                status = (
                    "waiting_user"
                    if result.error and result.error.code.endswith("CONFIRMATION_REQUIRED")
                    else "failed"
                )
                return DelegationResult(
                    status=status,
                    summary=result.error.message if result.error else "专业 Tool 执行失败",
                    warnings=[result.error.code] if result.error else [],
                    cost={"tool_calls": len(results)},
                    duration_ms=result.duration_ms or 0,
                )
            if result.data.get("status") == "waiting_user":
                return DelegationResult(
                    status="waiting_user",
                    summary="MCP Tool 需要用户确认后才能执行",
                    facts={
                        "execution_id": result.data.get("execution_id"),
                        "confirmation": result.data.get("confirmation", {}),
                    },
                    warnings=["MCP_CONFIRMATION_REQUIRED"],
                    cost={"tool_calls": len(results)},
                    duration_ms=result.duration_ms or 0,
                )
        return self._structured_result(results)

    def _structured_result(self, results: list[ToolResult]) -> DelegationResult:
        facts: dict[str, Any] = {}
        evidence_refs: list[str] = []
        artifact_refs: list[str] = []
        execution_refs: list[str] = []
        missing: list[str] = []
        warnings: list[str] = []
        for result in results:
            facts.update(self._facts(result))
            evidence_refs.extend(self._evidence_refs(result))
            artifact_refs.extend(self._artifact_refs(result))
            execution_refs.extend(self._execution_refs(result))
            warnings.extend(self._warnings(result))
        if not evidence_refs and self.agent_id in {"data_agent", "knowledge_agent", "mcp_agent"}:
            missing.append("Tool returned no verifiable evidence reference")
        return DelegationResult(
            status="completed",
            summary="专业 Agent 已通过既有 Tool Contract 完成执行",
            facts=facts,
            evidence_refs=list(dict.fromkeys(evidence_refs)),
            artifact_refs=list(dict.fromkeys(artifact_refs)),
            tool_execution_refs=list(dict.fromkeys(execution_refs)),
            missing_information=missing,
            warnings=warnings,
            cost={"tool_calls": len(results)},
            duration_ms=sum(result.duration_ms or 0 for result in results),
        )

    def _facts(self, result: ToolResult) -> dict[str, Any]:
        return dict(result.data.get("statistics", {}))

    def _evidence_refs(self, result: ToolResult) -> list[str]:
        return []

    def _artifact_refs(self, result: ToolResult) -> list[str]:
        refs: list[str] = []
        for artifact in result.data.get("artifacts", []) or []:
            if isinstance(artifact, dict) and artifact.get("id"):
                refs.append(str(artifact["id"]))
        return refs

    def _execution_refs(self, result: ToolResult) -> list[str]:
        return []

    @staticmethod
    def _warnings(result: ToolResult) -> list[str]:
        return [result.message] if result.message and not result.success else []


class DataAgent(_SpecializedAgent):
    agent_id = "data_agent"

    def _evidence_refs(self, result: ToolResult) -> list[str]:
        result_id = result.data.get("result_id")
        return [f"data_query:{result_id}"] if result_id else []


class KnowledgeAgent(_SpecializedAgent):
    agent_id = "knowledge_agent"

    def _evidence_refs(self, result: ToolResult) -> list[str]:
        citations = result.data.get("citations", []) or []
        return [
            f"rag_citation:{item.get('citation_id') or item.get('id')}"
            for item in citations
            if item.get("citation_id") or item.get("id")
        ]

    def _facts(self, result: ToolResult) -> dict[str, Any]:
        return {"citation_count": len(result.data.get("citations", []) or [])}


class GISAgent(_SpecializedAgent):
    agent_id = "gis_agent"

    async def run(
        self,
        request: DelegationRequest,
        calls: list[AgentToolCall],
        context: ToolContext,
    ) -> DelegationResult:
        result = await super().run(request, calls, context)
        run_id = result.facts.get("run_id")
        if not isinstance(run_id, str) or result.status != "completed":
            return result
        from app.workflow.persistence import WorkflowPersistence

        persistence = WorkflowPersistence(self.settings.database_url, settings=self.settings)
        deadline = asyncio.get_running_loop().time() + request.timeout_seconds
        snapshot = persistence.load_run_snapshot(run_id)
        while snapshot and snapshot["run"]["status"] in {"queued", "pending", "running"}:
            if asyncio.get_running_loop().time() >= deadline:
                return result.model_copy(
                    update={
                        "status": "waiting_dependency",
                        "summary": "Workflow Runtime 尚未完成，Mission 等待其持久化结果",
                    }
                )
            await asyncio.sleep(0.25)
            snapshot = persistence.load_run_snapshot(run_id)
        if not snapshot or snapshot["run"]["status"] != "completed":
            return result.model_copy(
                update={
                    "status": "failed",
                    "summary": "Workflow Runtime 未能完成",
                    "warnings": ["workflow_runtime_failed"],
                }
            )
        artifacts = snapshot["run"].get("output_artifacts_json") or {}
        artifact_ids = [
            str(item.get("id"))
            for item in artifacts.values()
            if isinstance(item, dict) and item.get("id")
        ]
        return result.model_copy(
            update={
                "facts": {**result.facts, "status": "completed", "artifacts": artifacts},
                "artifact_refs": list(dict.fromkeys([*result.artifact_refs, *artifact_ids])),
            }
        )

    def _facts(self, result: ToolResult) -> dict[str, Any]:
        data = result.data
        return {
            **dict(data.get("statistics", {})),
            **{
                key: data[key]
                for key in ("workflow", "workflow_id", "run_id", "status")
                if data.get(key) is not None
            },
        }

    def _evidence_refs(self, result: ToolResult) -> list[str]:
        run_id = result.data.get("run_id")
        return [f"workflow_run:{run_id}"] if run_id else []


class MCPAgent(_SpecializedAgent):
    agent_id = "mcp_agent"

    async def run(
        self,
        request: DelegationRequest,
        calls: list[AgentToolCall],
        context: ToolContext,
    ) -> DelegationResult:
        if any(not call.tool_id.startswith("mcp.") for call in calls):
            raise SpecializedAgentError("MCP Agent only accepts existing mcp.* Registry IDs")
        return await super().run(request, calls, context)

    def _evidence_refs(self, result: ToolResult) -> list[str]:
        execution_id = result.data.get("execution_id")
        return [f"mcp_execution:{execution_id}"] if execution_id else []

    def _execution_refs(self, result: ToolResult) -> list[str]:
        execution_id = result.data.get("execution_id")
        return [str(execution_id)] if execution_id else []


class ReportAgentAdapter(_SpecializedAgent):
    agent_id = "report_agent"

    async def run(
        self,
        request: DelegationRequest,
        calls: list[AgentToolCall],
        context: ToolContext,
    ) -> DelegationResult:
        result = await super().run(request, calls, context)
        if result.status != "completed":
            return result
        if not any(call.tool_id == "report.generate" for call in calls):
            return result
        run_id = result.facts.get("runId") or result.facts.get("run_id")
        if not isinstance(run_id, str):
            return result

        # report.generate publishes a durable Report Worker task.  A Mission
        # must not finish while that child runtime is still only planning or
        # generating; it waits on the persisted ReportRun just as GISAgent
        # waits on WorkflowPersistence.
        from app.reporting.runtime import PostgresReportRuntimeRepository

        database_url = context.metadata.get("report_database_url")
        repository = PostgresReportRuntimeRepository(
            database_url
            if isinstance(database_url, str)
            else (self.settings.report_database_url or self.settings.stage4_database_url),
            settings=self.settings,
        )
        deadline = asyncio.get_running_loop().time() + request.timeout_seconds
        snapshot = repository.get_run(run_id)
        while snapshot and snapshot.status in {"planning", "generating"}:
            if asyncio.get_running_loop().time() >= deadline:
                return result.model_copy(
                    update={
                        "status": "waiting_dependency",
                        "summary": "Report Runtime 尚未完成，Mission 等待其持久化结果",
                        "facts": {**result.facts, "report_run_status": snapshot.status},
                    }
                )
            await asyncio.sleep(0.25)
            snapshot = repository.get_run(run_id)
        if snapshot is None:
            return result.model_copy(
                update={
                    "status": "failed",
                    "summary": "Report Runtime 未找到持久化运行记录",
                    "warnings": ["report_run_not_found"],
                }
            )
        if snapshot.status == "completed":
            artifact_ids = [
                str(value)
                for value in snapshot.output_artifacts.values()
                if isinstance(value, str)
            ]
            return result.model_copy(
                update={
                    "facts": {
                        **result.facts,
                        "report_run_status": snapshot.status,
                        "status": snapshot.status,
                    },
                    "artifact_refs": list(dict.fromkeys([*result.artifact_refs, *artifact_ids])),
                }
            )
        if snapshot.status in {"waiting_dependency", "waiting_user"}:
            return result.model_copy(
                update={
                    "status": snapshot.status,
                    "summary": snapshot.error_message or "Report Runtime 等待外部依赖",
                    "facts": {**result.facts, "report_run_status": snapshot.status},
                }
            )
        return result.model_copy(
            update={
                "status": "failed",
                "summary": snapshot.error_message or "Report Runtime 执行失败",
                "warnings": [snapshot.error_code or "report_runtime_failed"],
                "facts": {**result.facts, "report_run_status": snapshot.status},
            }
        )

    def _facts(self, result: ToolResult) -> dict[str, Any]:
        data = result.data
        return {
            key: data[key]
            for key in (
                "planId",
                "plan_id",
                "reportId",
                "report_id",
                "runId",
                "artifactId",
                "status",
            )
            if data.get(key) is not None
        } | ({"plan_id": data["planId"]} if data.get("planId") else {})

    def _artifact_refs(self, result: ToolResult) -> list[str]:
        data = result.data
        return [str(data[key]) for key in ("artifactId", "artifact_id") if data.get(key)]
