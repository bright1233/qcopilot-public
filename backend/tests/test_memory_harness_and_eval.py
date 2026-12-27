from __future__ import annotations

import pytest

from app.agent.contracts import AgentBudget, AgentContext
from app.agent.harness import AgentBudgetExceeded, AgentExecutionHarness
from app.evals.runner import run_memory_dataset_eval
from app.mission.agents import AgentPolicy, ModelPolicy


def _harness(memory_tokens: int, max_memory_tokens: int = 10) -> AgentExecutionHarness:
    context = AgentContext(
        run_id="run-1",
        agent_run_id="agent-run-1",
        agent_id="memory-test",
        task_id="task-1",
        project_id="project-1",
        trace_id="trace-1",
        budget=AgentBudget(max_memory_tokens=max_memory_tokens),
        metadata={"memory_input_tokens": memory_tokens},
    )
    policy = AgentPolicy(
        agent_id="memory-test",
        description="test",
        model_policy=ModelPolicy(primary_model="mock"),
    )
    return AgentExecutionHarness(policy=policy, context=context)


def test_memory_budget_is_enforced_before_agent_execution() -> None:
    with pytest.raises(AgentBudgetExceeded):
        _harness(11)
    harness = _harness(8)
    assert harness.usage.memory_tokens == 8
    with pytest.raises(AgentBudgetExceeded):
        harness.record_memory_context(11)


def test_memory_dataset_has_security_and_multiturn_coverage() -> None:
    result = run_memory_dataset_eval()
    assert result["status"] == "PASS"
    assert result["total"] >= 60
    assert result["security_case_count"] > 0
