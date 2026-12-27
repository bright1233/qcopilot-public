from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.db.models import MissionCostRecord


class BudgetExceededError(RuntimeError):
    """Raised before a Mission operation would exceed a configured limit."""


class MissionBudgetPolicy(BaseModel):
    max_llm_calls: int = Field(default=100, ge=0)
    max_input_tokens: int = Field(default=200_000, ge=0)
    max_output_tokens: int = Field(default=100_000, ge=0)
    max_tool_calls: int = Field(default=100, ge=0)
    max_workflow_runs: int = Field(default=20, ge=0)
    max_mcp_calls: int = Field(default=20, ge=0)
    max_report_runs: int = Field(default=10, ge=0)
    max_duration_seconds: int = Field(default=3600, ge=0)
    max_retries: int = Field(default=10, ge=0)
    max_delegations: int = Field(default=32, ge=0)


class MissionBudgetUsage(BaseModel):
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: int = 0
    workflow_runs: int = 0
    mcp_calls: int = 0
    report_runs: int = 0
    duration_seconds: int = 0
    retries: int = 0
    delegations: int = 0


class MissionBudgetRuntime:
    def __init__(
        self, policy: MissionBudgetPolicy, usage: MissionBudgetUsage | None = None
    ) -> None:
        self.policy = policy
        self.usage = usage or MissionBudgetUsage()

    def consume(self, **delta: int) -> MissionBudgetUsage:
        candidate = self.usage.model_copy(
            update={key: getattr(self.usage, key) + value for key, value in delta.items()}
        )
        limits = {
            "llm_calls": "max_llm_calls",
            "input_tokens": "max_input_tokens",
            "output_tokens": "max_output_tokens",
            "tool_calls": "max_tool_calls",
            "workflow_runs": "max_workflow_runs",
            "mcp_calls": "max_mcp_calls",
            "report_runs": "max_report_runs",
            "duration_seconds": "max_duration_seconds",
            "retries": "max_retries",
            "delegations": "max_delegations",
        }
        for key, limit_key in limits.items():
            if getattr(candidate, key) > getattr(self.policy, limit_key):
                raise BudgetExceededError(f"Mission budget exceeded: {key}")
        self.usage = candidate
        return self.usage


class CostLedger:
    """Durable count/token ledger; no vendor currency is inferred."""

    def __init__(self, database_url: str) -> None:
        self.engine = create_engine(database_url, pool_pre_ping=True)
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    def append(
        self,
        mission_run_id: str,
        *,
        agent_id: str,
        model: str | None = None,
        tool_id: str | None = None,
        llm_call: bool = False,
        input_tokens: int = 0,
        output_tokens: int = 0,
        tool_calls: int = 0,
        workflow_runs: int = 0,
        mcp_executions: int = 0,
        report_runs: int = 0,
        duration_ms: int = 0,
        step_run_id: str | None = None,
        delegation_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        with self.session_factory() as session:
            row = MissionCostRecord(
                id=f"mission_cost_{uuid4().hex[:24]}",
                mission_run_id=mission_run_id,
                step_run_id=step_run_id,
                delegation_id=delegation_id,
                agent_id=agent_id,
                model=model,
                llm_call=llm_call,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                tool_id=tool_id,
                execution_count=tool_calls,
                workflow_runs=workflow_runs,
                mcp_executions=mcp_executions,
                report_runs=report_runs,
                duration_ms=duration_ms,
                metadata_json=metadata or {},
                created_at=datetime.now(UTC),
            )
            session.add(row)
            session.commit()
            return row.id

    def totals(self, mission_run_id: str) -> dict[str, int]:
        fields = {
            "input_tokens": MissionCostRecord.input_tokens,
            "output_tokens": MissionCostRecord.output_tokens,
            "tool_calls": MissionCostRecord.execution_count,
            "workflow_runs": MissionCostRecord.workflow_runs,
            "mcp_calls": MissionCostRecord.mcp_executions,
            "report_runs": MissionCostRecord.report_runs,
            "duration_ms": MissionCostRecord.duration_ms,
        }
        with self.session_factory() as session:
            return {
                key: int(
                    session.scalar(
                        select(func.coalesce(func.sum(column), 0)).where(
                            MissionCostRecord.mission_run_id == mission_run_id
                        )
                    )
                    or 0
                )
                for key, column in fields.items()
            }
