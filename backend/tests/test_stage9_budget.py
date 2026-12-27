from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine

from app.db.base import Base
from app.db.models import Mission, MissionRun, Project
from app.mission.budget import (
    BudgetExceededError,
    CostLedger,
    MissionBudgetPolicy,
    MissionBudgetRuntime,
)


def test_budget_is_fail_closed_and_tracks_runtime_counters() -> None:
    runtime = MissionBudgetRuntime(
        MissionBudgetPolicy(max_tool_calls=2, max_retries=1, max_duration_seconds=100)
    )
    runtime.consume(tool_calls=1, duration_seconds=10)
    assert runtime.usage.tool_calls == 1
    with pytest.raises(BudgetExceededError):
        runtime.consume(tool_calls=2)
    with pytest.raises(BudgetExceededError):
        runtime.consume(retries=2)


def test_cost_ledger_persists_counts_without_fabricating_currency(tmp_path) -> None:
    url = f"sqlite:///{tmp_path / 'cost.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    ledger = CostLedger(url)
    with ledger.session_factory() as session:
        now = datetime.now(UTC)
        session.add(
            Project(
                id="project_001",
                name="Cost Test",
                description="",
                status="active",
                updated_at=now,
                metadata_json={},
            )
        )
        session.add(
            Mission(
                id="mission_cost",
                project_id="project_001",
                title="Cost",
                goal="Cost",
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            MissionRun(
                id="run_cost",
                mission_id="mission_cost",
                status="running",
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()
    ledger.append(
        "run_cost",
        agent_id="data_agent",
        model="gateway.default",
        tool_id="data.query",
        tool_calls=1,
        input_tokens=10,
        output_tokens=5,
        duration_ms=20,
    )
    totals = ledger.totals("run_cost")
    assert totals["tool_calls"] == 1
    assert totals["input_tokens"] == 10
    assert "currency" not in totals
