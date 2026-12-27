"""Execution guardrails and replay primitives for single-Agent runs."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Protocol, TypeVar

from jsonschema import ValidationError as JSONSchemaValidationError
from jsonschema import validate as validate_json_schema
from pydantic import BaseModel

from app.agent.contracts import AgentBudget, AgentContext, AgentResult, AgentUsage, ToolSpec
from app.llm.gateway import LLMGateway
from app.llm.models import LLMRequest, LLMResponse
from app.mission.agents import AgentPolicy, ModelPolicy


class AgentHarnessError(RuntimeError):
    """A hard runtime policy rejected an Agent operation."""


class AgentBudgetExceeded(AgentHarnessError):
    """An Agent exceeded its call, token, tool or wall-clock budget."""


class AgentReplayStore(Protocol):
    def get(self, replay_key: str) -> AgentResult | None: ...

    def put(self, replay_key: str, result: AgentResult) -> None: ...


class InMemoryReplayStore:
    """Small deterministic replay store for tests and local development."""

    def __init__(self) -> None:
        self._results: dict[str, AgentResult] = {}

    def get(self, replay_key: str) -> AgentResult | None:
        result = self._results.get(replay_key)
        return result.model_copy(deep=True) if result is not None else None

    def put(self, replay_key: str, result: AgentResult) -> None:
        self._results[replay_key] = result.model_copy(deep=True)


def canonical_digest(value: Any) -> str:
    """Return a stable digest for structured input without logging its contents."""

    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def replay_key(
    *,
    agent_id: str,
    agent_version: str,
    prompt_version: str,
    input_payload: Any,
    context_fingerprint: Any,
) -> str:
    """Key replay results by all inputs that can change an Agent's answer."""

    return canonical_digest(
        {
            "agent_id": agent_id,
            "agent_version": agent_version,
            "prompt_version": prompt_version,
            "input": input_payload,
            "context": context_fingerprint,
        }
    )


AgentCallable = Callable[[AgentContext, dict[str, Any]], Awaitable[AgentResult]]
StructuredModel = TypeVar("StructuredModel", bound=BaseModel)


class AgentExecutionHarness:
    """Apply policy, budget, deadline and output-schema checks around an Agent."""

    def __init__(
        self,
        *,
        policy: AgentPolicy,
        context: AgentContext,
        replay_store: AgentReplayStore | None = None,
    ) -> None:
        if policy.agent_id != context.agent_id:
            raise AgentHarnessError("AgentContext agent_id does not match AgentPolicy")
        if not policy.enabled:
            raise AgentHarnessError("Agent is disabled by policy")
        if context.budget.max_tool_calls > policy.max_tool_calls:
            raise AgentHarnessError("context tool budget exceeds AgentPolicy")
        if context.budget.max_retries > policy.max_retries:
            raise AgentHarnessError("context retry budget exceeds AgentPolicy")
        if context.budget.max_duration_seconds > policy.max_duration_seconds:
            raise AgentHarnessError("context duration budget exceeds AgentPolicy")
        memory_tokens = int(context.metadata.get("memory_input_tokens") or 0)
        if memory_tokens < 0 or memory_tokens > context.budget.max_memory_tokens:
            raise AgentBudgetExceeded("Agent memory-token budget exceeded")
        self.policy = policy
        self.context = context
        self.replay_store = replay_store
        self.started_at = time.monotonic()
        self._usage = AgentUsage(memory_tokens=memory_tokens)
        self._seen_tool_calls: set[str] = set()

    @property
    def usage(self) -> AgentUsage:
        return self._usage.model_copy(deep=True)

    def authorize_tool(self, tool: ToolSpec, *, params: dict[str, Any]) -> str:
        """Authorize a registered tool and return its non-reversible call key."""

        tool_id = tool.name
        if tool_id not in self.context.allowed_tool_ids:
            raise AgentHarnessError(f"tool is outside the invocation allowlist: {tool_id}")
        tags = set(tool.tags) | {tool.category}
        if not self.policy.allows_tool(tool_id, tags=tags):
            raise AgentHarnessError(f"AgentPolicy denies tool: {tool_id}")
        snapshot_tool_ids = self.context.permission_snapshot.get("allowed_tool_ids")
        if isinstance(snapshot_tool_ids, list) and tool_id not in snapshot_tool_ids:
            raise AgentHarnessError(f"permission snapshot denies tool: {tool_id}")
        if (
            tool.requires_confirmation or tool.risk_level in {"high", "critical"}
        ) and not self.context.confirmed:
            raise AgentHarnessError(f"tool requires user confirmation: {tool_id}")
        self._check_deadline()
        signature = canonical_digest({"tool_id": tool_id, "params": params})
        if signature in self._seen_tool_calls and (
            not tool.idempotent or tool.side_effect in {"write", "external_side_effect"}
        ):
            raise AgentHarnessError(f"duplicate tool call rejected: {tool_id}")
        if self._usage.tool_calls >= self.context.budget.max_tool_calls:
            raise AgentBudgetExceeded("Agent tool-call budget exceeded")
        self._seen_tool_calls.add(signature)
        self._usage = self._usage.model_copy(update={"tool_calls": self._usage.tool_calls + 1})
        return signature

    def record_model_call(self, *, input_tokens: int = 0, output_tokens: int = 0) -> None:
        if input_tokens < 0 or output_tokens < 0:
            raise ValueError("token counts cannot be negative")
        next_usage = self._usage.model_copy(
            update={
                "llm_calls": self._usage.llm_calls + 1,
                "input_tokens": self._usage.input_tokens + input_tokens,
                "output_tokens": self._usage.output_tokens + output_tokens,
            }
        )
        budget = self.context.budget
        if next_usage.llm_calls > budget.max_llm_calls:
            raise AgentBudgetExceeded("Agent LLM-call budget exceeded")
        if next_usage.input_tokens > budget.max_input_tokens:
            raise AgentBudgetExceeded("Agent input-token budget exceeded")
        if next_usage.output_tokens > budget.max_output_tokens:
            raise AgentBudgetExceeded("Agent output-token budget exceeded")
        self._check_deadline()
        self._usage = next_usage

    def record_memory_context(self, tokens: int) -> None:
        """Account for bounded memory context before an LLM call."""

        if tokens < 0:
            raise ValueError("memory token count cannot be negative")
        if tokens > self.context.budget.max_memory_tokens:
            raise AgentBudgetExceeded("Agent memory-token budget exceeded")
        self._usage = self._usage.model_copy(update={"memory_tokens": tokens})

    async def invoke(
        self,
        agent: AgentCallable,
        payload: dict[str, Any],
        *,
        use_replay: bool = False,
        key: str | None = None,
    ) -> AgentResult:
        if use_replay:
            if self.replay_store is None or not key:
                raise AgentHarnessError("replay requires a replay store and replay key")
            cached = self.replay_store.get(key)
            if cached is not None:
                return cached

        self._check_deadline()
        timeout = min(
            self.context.budget.max_duration_seconds,
            self.policy.max_duration_seconds,
        ) - (time.monotonic() - self.started_at)
        try:
            result = await asyncio.wait_for(
                agent(self.context, payload), timeout=max(0.001, timeout)
            )
        except TimeoutError as exc:
            raise AgentBudgetExceeded("Agent wall-clock budget exceeded") from exc

        self._validate_result(result)
        elapsed_ms = max(0, round((time.monotonic() - self.started_at) * 1000))
        result = result.model_copy(
            update={
                "usage": result.usage.model_copy(
                    update={
                        "duration_ms": max(result.usage.duration_ms, elapsed_ms),
                        "tool_calls": max(result.usage.tool_calls, self._usage.tool_calls),
                    }
                ),
                "created_at": datetime.now(UTC),
            }
        )
        if use_replay and self.replay_store is not None and key:
            self.replay_store.put(key, result)
        return result

    def _validate_result(self, result: AgentResult) -> None:
        if result.agent_id != self.context.agent_id:
            raise AgentHarnessError("AgentResult agent_id does not match invocation")
        if result.run_id != self.context.run_id:
            raise AgentHarnessError("AgentResult run_id does not match invocation")
        if result.agent_run_id != self.context.agent_run_id:
            raise AgentHarnessError("AgentResult agent_run_id does not match invocation")
        schema = self.policy.output_schema
        if schema:
            try:
                validate_json_schema(instance=result.output, schema=schema)
            except JSONSchemaValidationError as exc:
                raise AgentHarnessError(f"Agent output violates its schema: {exc.message}") from exc
        for ref in [*result.evidence_refs, *result.artifact_refs]:
            if ref.project_id != self.context.project_id or ref.run_id != self.context.run_id:
                raise AgentHarnessError("AgentResult contains a cross-scope reference")

    def _check_deadline(self) -> None:
        maximum = min(
            self.context.budget.max_duration_seconds,
            self.policy.max_duration_seconds,
        )
        if time.monotonic() - self.started_at >= maximum:
            raise AgentBudgetExceeded("Agent wall-clock budget exceeded")


class StructuredLLMHarness:
    """Route structured model calls through the common Agent harness.

    Intent routing and task planning are model nodes even though they do not
    execute tools.  Keeping them behind this adapter gives them the same
    bounded LLM-call count, wall-clock deadline, replay boundary and typed
    result contract as domain Agents.
    """

    def __init__(
        self,
        *,
        gateway: LLMGateway,
        agent_id: str,
        operation_id: str,
        project_id: str = "system",
        llm_role: str,
        max_llm_calls: int,
        max_duration_seconds: int,
        max_input_tokens: int = 40_000,
        max_output_tokens: int = 12_000,
    ) -> None:
        if max_llm_calls < 1:
            raise ValueError("structured harness requires at least one LLM call")
        run_id = f"{agent_id}:{operation_id}"[:96]
        context = AgentContext(
            run_id=run_id,
            agent_run_id=run_id,
            agent_id=agent_id,
            task_id=run_id,
            project_id=project_id or "system",
            trace_id=f"{run_id}:trace"[:128],
            budget=AgentBudget(
                max_llm_calls=max_llm_calls,
                max_input_tokens=max_input_tokens,
                max_output_tokens=max_output_tokens,
                max_tool_calls=0,
                max_retries=0,
                max_duration_seconds=max_duration_seconds,
            ),
            metadata={"harness_scope": "structured_model", "llm_role": llm_role},
        )
        policy = AgentPolicy(
            agent_id=agent_id,
            description=f"Structured {agent_id} model node",
            allowed_capabilities=frozenset({"structured_model"}),
            model_policy=ModelPolicy(
                primary_model=llm_role,
                max_tokens=max_output_tokens,
                temperature_policy="deterministic_structured",
            ),
            max_tool_calls=0,
            max_retries=0,
            max_duration_seconds=max_duration_seconds,
        )
        self.gateway = gateway
        self.harness = AgentExecutionHarness(policy=policy, context=context)

    @property
    def usage(self) -> AgentUsage:
        return self.harness.usage

    async def structured(
        self,
        request: LLMRequest,
        response_model: type[StructuredModel],
    ) -> StructuredModel:
        async def invoke(context: AgentContext, payload: dict[str, Any]) -> AgentResult:
            # Count the attempted provider call before awaiting it, so a
            # timeout or provider error cannot be retried outside the budget.
            self.harness.record_model_call()
            value = await self.gateway.structured(payload["request"], response_model)
            parsed = response_model.model_validate(value)
            return AgentResult(
                status="completed",
                run_id=context.run_id,
                agent_run_id=context.agent_run_id,
                agent_id=context.agent_id,
                summary="structured model output",
                output=parsed.model_dump(mode="json"),
                usage=self.harness.usage,
            )

        result = await self.harness.invoke(invoke, {"request": request})
        return response_model.model_validate(result.output)

    async def chat(self, request: LLMRequest) -> LLMResponse:
        """Run a non-structured repair/fallback call under the same budget."""

        async def invoke(context: AgentContext, payload: dict[str, Any]) -> AgentResult:
            self.harness.record_model_call()
            response = await self.gateway.chat(payload["request"])
            parsed = LLMResponse.model_validate(response)
            return AgentResult(
                status="completed",
                run_id=context.run_id,
                agent_run_id=context.agent_run_id,
                agent_id=context.agent_id,
                summary="chat model output",
                output=parsed.model_dump(mode="json"),
                usage=self.harness.usage,
            )

        result = await self.harness.invoke(invoke, {"request": request})
        return LLMResponse.model_validate(result.output)


__all__ = [
    "AgentBudgetExceeded",
    "AgentExecutionHarness",
    "AgentHarnessError",
    "AgentReplayStore",
    "StructuredLLMHarness",
    "InMemoryReplayStore",
    "canonical_digest",
    "replay_key",
]
