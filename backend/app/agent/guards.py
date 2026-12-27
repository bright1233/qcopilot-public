"""Hard runtime guards for the bounded Agent execution loop.

The planner is allowed to propose work, but it must not be able to remove
runtime safety limits.  This small stateful guard is deliberately independent
from the LLM and from any tool implementation so it can be tested directly
and reused by the graph runtime.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class GuardDecision:
    """The result of a guard check."""

    allowed: bool
    code: str | None = None
    reason: str | None = None
    count: int | None = None


@dataclass
class AgentLoopGuard:
    """Bound tool execution by iterations, time, progress and failures."""

    max_iterations: int = 12
    timeout_seconds: float = 180.0
    max_same_failure_reason: int = 2
    no_progress_limit: int = 2
    started_at: float = field(default_factory=time.monotonic)
    iterations: int = 0
    seen_calls: set[str] = field(default_factory=set)
    failure_counts: dict[str, int] = field(default_factory=dict)
    _last_progress_marker: str | None = None
    _no_progress_count: int = 0

    def before_call(self, tool_name: str, params: dict[str, Any]) -> GuardDecision:
        """Check hard limits before a tool request is sent."""

        if self._timed_out():
            return GuardDecision(
                False,
                code="AGENT_TIMEOUT",
                reason="Agent 执行超过最大时间限制。",
            )
        if self.iterations >= max(1, self.max_iterations):
            return GuardDecision(
                False,
                code="MAX_AGENT_ITERATIONS",
                reason="Agent 执行达到最大迭代次数。",
                count=self.iterations,
            )

        signature = json.dumps(
            {"tool_name": tool_name, "params": params},
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
        if signature in self.seen_calls:
            return GuardDecision(
                False,
                code="LOOP_DETECTED",
                reason="检测到重复的 Tool 与参数组合。",
                count=self.iterations,
            )
        self.seen_calls.add(signature)
        self.iterations += 1
        return GuardDecision(True, count=self.iterations)

    def after_result(self, progress_marker: str) -> GuardDecision:
        """Detect repeated results that do not move the execution forward."""

        if self._last_progress_marker == progress_marker:
            self._no_progress_count += 1
        else:
            self._no_progress_count = 0
        self._last_progress_marker = progress_marker
        if self._no_progress_count >= max(1, self.no_progress_limit):
            return GuardDecision(
                False,
                code="NO_AGENT_PROGRESS",
                reason="连续执行没有产生新的进展。",
                count=self._no_progress_count,
            )
        if self._timed_out():
            return GuardDecision(
                False,
                code="AGENT_TIMEOUT",
                reason="Agent 执行超过最大时间限制。",
            )
        return GuardDecision(True, count=self._no_progress_count)

    def record_failure(self, reason: str) -> GuardDecision:
        """Count identical failure causes for diagnostics and loop control."""

        normalized = " ".join(str(reason).split()) or "UNKNOWN_TOOL_ERROR"
        count = self.failure_counts.get(normalized, 0) + 1
        self.failure_counts[normalized] = count
        if count >= max(1, self.max_same_failure_reason):
            return GuardDecision(
                False,
                code="REPEATED_FAILURE",
                reason=normalized,
                count=count,
            )
        return GuardDecision(True, count=count, reason=normalized)

    def _timed_out(self) -> bool:
        return time.monotonic() - self.started_at >= max(0.001, self.timeout_seconds)
