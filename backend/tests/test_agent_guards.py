from __future__ import annotations

import time

from app.agent.guards import AgentLoopGuard


def test_guard_blocks_duplicate_tool_and_parameter_signature() -> None:
    guard = AgentLoopGuard(max_iterations=3)

    assert guard.before_call("data.query", {"message": "金矿点"}).allowed is True
    decision = guard.before_call("data.query", {"message": "金矿点"})

    assert decision.allowed is False
    assert decision.code == "LOOP_DETECTED"


def test_guard_enforces_iteration_limit_and_repeated_failure_count() -> None:
    guard = AgentLoopGuard(max_iterations=1, max_same_failure_reason=2)

    assert guard.before_call("data.query", {"message": "一次"}).allowed is True
    limit = guard.before_call("rag.search", {"message": "二次"})
    assert limit.code == "MAX_AGENT_ITERATIONS"

    first = guard.record_failure("TOOL_TIMEOUT")
    second = guard.record_failure("TOOL_TIMEOUT")
    assert first.allowed is True
    assert second.allowed is False
    assert second.code == "REPEATED_FAILURE"


def test_guard_detects_no_progress_and_timeout() -> None:
    guard = AgentLoopGuard(no_progress_limit=1, timeout_seconds=10)
    assert guard.after_result("same").allowed is True
    no_progress = guard.after_result("same")
    assert no_progress.code == "NO_AGENT_PROGRESS"

    expired = AgentLoopGuard(timeout_seconds=0.05)
    time.sleep(0.2)
    timeout = expired.before_call("data.query", {})
    assert timeout.code == "AGENT_TIMEOUT"
