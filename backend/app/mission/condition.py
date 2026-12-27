from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ConditionOperator = Literal[
    "equals",
    "not_equals",
    "gt",
    "gte",
    "lt",
    "lte",
    "contains",
    "exists",
    "count_gt",
]


class ConditionError(ValueError):
    """Raised when a Mission condition is not a supported structured expression."""


class ConditionResult(BaseModel):
    matched: bool
    operator: ConditionOperator
    fact_ref: str
    actual_value: Any = None
    expected_value: Any = None
    reason_code: str = Field(min_length=1)


class MissionConditionEvaluator:
    def evaluate(self, condition: dict[str, Any], facts: dict[str, Any]) -> ConditionResult:
        operator = condition.get("operator")
        if operator not in {
            "equals",
            "not_equals",
            "gt",
            "gte",
            "lt",
            "lte",
            "contains",
            "exists",
            "count_gt",
        }:
            raise ConditionError("unsupported condition operator")
        fact_ref = condition.get("fact_ref")
        if not isinstance(fact_ref, str) or not fact_ref:
            raise ConditionError("condition fact_ref is required")
        found, actual = self._lookup(facts, fact_ref)
        if not found:
            raise ConditionError(f"structured fact is missing: {fact_ref}")
        expected = condition.get("value")
        try:
            matched = self._compare(operator, actual, expected)
        except (TypeError, ValueError) as exc:
            raise ConditionError("condition operands are not comparable") from exc
        return ConditionResult(
            matched=matched,
            operator=operator,
            fact_ref=fact_ref,
            actual_value=actual,
            expected_value=expected,
            reason_code="matched" if matched else "not_matched",
        )

    @staticmethod
    def _lookup(facts: dict[str, Any], ref: str) -> tuple[bool, Any]:
        current: Any = facts
        for part in ref.split("."):
            if not isinstance(current, dict) or part not in current:
                return False, None
            current = current[part]
        return True, current

    @staticmethod
    def _compare(operator: str, actual: Any, expected: Any) -> bool:
        if operator == "equals":
            return actual == expected
        if operator == "not_equals":
            return actual != expected
        if operator == "gt":
            return actual > expected
        if operator == "gte":
            return actual >= expected
        if operator == "lt":
            return actual < expected
        if operator == "lte":
            return actual <= expected
        if operator == "contains":
            return expected in actual
        if operator == "exists":
            return bool(actual)
        if operator == "count_gt":
            return len(actual) > expected
        raise ConditionError("unsupported condition operator")
