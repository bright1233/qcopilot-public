from __future__ import annotations

import asyncio

import pytest
from pydantic import BaseModel, ValidationError

from app.agent.contracts import (
    AgentBudget,
    AgentContext,
    AgentResult,
    ArtifactRef,
    EventEnvelope,
    EvidenceRef,
)
from app.agent.harness import (
    AgentBudgetExceeded,
    AgentExecutionHarness,
    AgentHarnessError,
    InMemoryReplayStore,
    StructuredLLMHarness,
    replay_key,
)
from app.llm.models import LLMRequest
from app.mission.agents import AgentRegistry
from app.tools.schemas import ToolDefinition


def _context(
    *,
    allowed_tool_ids: tuple[str, ...] = (),
    permission_tool_ids: list[str] | None = None,
) -> AgentContext:
    return AgentContext(
        run_id="run-1",
        agent_run_id="agent-run-1",
        agent_id="knowledge_agent",
        task_id="task-1",
        project_id="project-1",
        trace_id="trace-1",
        allowed_tool_ids=allowed_tool_ids,
        permission_snapshot={
            "project_id": "project-1",
            **(
                {"allowed_tool_ids": permission_tool_ids}
                if permission_tool_ids is not None
                else {}
            ),
        },
        budget=AgentBudget(
            max_llm_calls=2,
            max_tool_calls=2,
            max_retries=1,
            max_duration_seconds=120,
        ),
    )


def _result(*, output: dict | None = None, status: str = "completed") -> AgentResult:
    return AgentResult(
        status=status,
        run_id="run-1",
        agent_run_id="agent-run-1",
        agent_id="knowledge_agent",
        output=output
        or {"facts": [], "evidence_refs": [], "artifact_refs": [], "missing_information": []},
        errors=[{"code": "FAILED", "message": "failed"}] if status == "failed" else [],
    )


def test_agent_context_rejects_cross_project_permission_snapshot() -> None:
    with pytest.raises(ValidationError, match="project scope"):
        AgentContext(
            run_id="run-1",
            agent_run_id="agent-run-1",
            agent_id="knowledge_agent",
            task_id="task-1",
            project_id="project-1",
            trace_id="trace-1",
            permission_snapshot={"project_id": "project-2"},
        )


def test_agent_result_rejects_cross_run_and_cross_project_references() -> None:
    with pytest.raises(ValidationError, match="another run"):
        AgentResult(
            status="completed",
            run_id="run-1",
            agent_run_id="agent-run-1",
            agent_id="knowledge_agent",
            evidence_refs=[
                EvidenceRef(
                    source_type="rag_citation",
                    source_id="citation-1",
                    project_id="project-1",
                    run_id="run-2",
                )
            ],
        )

    with pytest.raises(ValidationError, match="cross project"):
        AgentResult(
            status="completed",
            run_id="run-1",
            agent_run_id="agent-run-1",
            agent_id="knowledge_agent",
            evidence_refs=[
                EvidenceRef(
                    source_type="rag_citation",
                    source_id="citation-1",
                    project_id="project-1",
                    run_id="run-1",
                )
            ],
            artifact_refs=[
                ArtifactRef(
                    artifact_type="report",
                    artifact_id="report-1",
                    project_id="project-2",
                    run_id="run-1",
                )
            ],
        )


def test_event_envelope_has_version_and_stable_scope() -> None:
    event = EventEnvelope(
        event_id="event-1",
        event_type="agent.completed",
        run_id="run-1",
        task_id="task-1",
        agent_id="knowledge_agent",
        data={"status": "completed"},
    )
    assert event.schema_version == 1
    assert event.data["status"] == "completed"


def test_harness_enforces_tool_allowlist_confirmation_and_duplicate_calls() -> None:
    policy = AgentRegistry.default().get("knowledge_agent")
    harness = AgentExecutionHarness(
        policy=policy,
        context=_context(allowed_tool_ids=("rag.search",)),
    )
    tool = ToolDefinition(
        name="rag.search",
        display_name="知识库检索",
        description="搜索已授权知识库",
        category="rag",
        risk_level="low",
    )

    harness.authorize_tool(tool, params={"query": "矿床"})
    harness.authorize_tool(tool, params={"query": "矿床"})

    non_idempotent = tool.model_copy(update={"idempotent": False, "side_effect": "write"})
    guarded = AgentExecutionHarness(
        policy=policy,
        context=_context(allowed_tool_ids=("rag.search",)),
    )
    guarded.authorize_tool(non_idempotent, params={"query": "矿床"})
    with pytest.raises(AgentHarnessError, match="duplicate"):
        guarded.authorize_tool(non_idempotent, params={"query": "矿床"})

    high_risk = tool.model_copy(update={"risk_level": "high"})
    with pytest.raises(AgentHarnessError, match="confirmation"):
        guarded.authorize_tool(high_risk, params={"query": "矿床"})

    other = tool.model_copy(update={"name": "data.query", "category": "data"})
    with pytest.raises(AgentHarnessError, match="allowlist"):
        harness.authorize_tool(other, params={})

    permission_denied = AgentExecutionHarness(
        policy=policy,
        context=_context(
            allowed_tool_ids=("rag.search",),
            permission_tool_ids=[],
        ),
    )
    with pytest.raises(AgentHarnessError, match="permission snapshot"):
        permission_denied.authorize_tool(tool, params={"query": "越权"})


def test_harness_limits_model_usage_and_validates_agent_output() -> None:
    policy = AgentRegistry.default().get("knowledge_agent")
    harness = AgentExecutionHarness(policy=policy, context=_context())
    harness.record_model_call(input_tokens=10, output_tokens=4)
    harness.record_model_call(input_tokens=8, output_tokens=3)
    with pytest.raises(AgentBudgetExceeded, match="LLM-call"):
        harness.record_model_call()

    invalid_policy = policy.model_copy(update={"output_schema": {"type": "string"}})
    invalid_harness = AgentExecutionHarness(policy=invalid_policy, context=_context())

    async def invoke(_context: AgentContext, _payload: dict) -> AgentResult:
        return _result()

    with pytest.raises(AgentHarnessError, match="output violates"):
        asyncio.run(invalid_harness.invoke(invoke, {}))


def test_replay_store_uses_versioned_input_key_and_returns_copy() -> None:
    key = replay_key(
        agent_id="knowledge_agent",
        agent_version="1",
        prompt_version="3",
        input_payload={"query": "矿床"},
        context_fingerprint={"project_id": "project-1"},
    )
    store = InMemoryReplayStore()
    result = _result()
    store.put(key, result)
    first = store.get(key)
    assert first is not None
    first.output["changed"] = True
    assert "changed" not in store.get(key).output


def test_structured_model_nodes_use_harness_call_budget() -> None:
    class Output(BaseModel):
        value: int

    class Gateway:
        calls = 0

        async def structured(self, _request, _response_model):
            self.calls += 1
            return Output(value=self.calls)

    gateway = Gateway()
    harness = StructuredLLMHarness(
        gateway=gateway,
        agent_id="intent_router",
        operation_id="budget-test",
        llm_role="router",
        max_llm_calls=1,
        max_duration_seconds=30,
    )
    request = LLMRequest(role="router", messages=[])

    first = asyncio.run(harness.structured(request, Output))
    assert first.value == 1
    assert harness.usage.llm_calls == 1
    with pytest.raises(AgentBudgetExceeded, match="LLM-call"):
        asyncio.run(harness.structured(request, Output))
