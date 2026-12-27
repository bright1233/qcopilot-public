import pytest

from app.evals.gate import run_follow_up_gates
from app.evals.runner import (
    load_cases,
    run_planner_eval,
    run_query_strategy_eval,
    run_router_eval,
)


def test_evaluation_case_counts() -> None:
    assert len(load_cases("router_cases.json")) >= 50
    assert len(load_cases("planner_cases.json")) >= 20


def test_query_strategy_evaluation_has_fifty_cases_per_strategy() -> None:
    result = run_query_strategy_eval()

    assert result["status"] == "PASS"
    assert result["total"] == 150
    assert result["counts"] == {"attr": 50, "agent": 50, "file": 50}
    assert result["accuracy"] == 1.0
    assert result["required_categories_present"] is True


def test_follow_up_evaluation_gate_passes() -> None:
    result = run_follow_up_gates()
    assert result["status"] == "PASS"


@pytest.mark.asyncio
async def test_router_evaluation_passes() -> None:
    result = await run_router_eval()
    assert result["total"] >= 50
    assert result["accuracy"] == 1
    assert result["failed_cases"] == []


@pytest.mark.asyncio
async def test_planner_evaluation_passes() -> None:
    result = await run_planner_eval()
    assert result["total"] >= 20
    assert result["accuracy"] == 1
    assert result["failed_cases"] == []
