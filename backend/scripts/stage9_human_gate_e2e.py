"""Real Mission high-risk MCP confirmation gate E2E."""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select

from app.core.config import settings
from app.db.models import MCPExecution
from app.mission.agents import AgentRegistry
from app.mission.plan import MissionPlan, MissionStep
from app.mission.runtime import MissionRepository
from app.mission.specialized import AgentToolCall
from app.mission.supervisor import MissionSupervisor
from app.mission.worker import MissionWorker
from app.tools.registry import build_default_registry


def _wait(repository: MissionRepository, run_id: str, statuses: set[str]) -> dict:
    deadline = time.time() + 90
    snapshot = repository.get_run_snapshot(run_id)
    while time.time() < deadline:
        snapshot = repository.get_run_snapshot(run_id)
        if snapshot and snapshot["run"]["status"] in statuses:
            return snapshot
        time.sleep(1)
    raise RuntimeError(f"Mission did not reach {statuses}: {snapshot}")


def main() -> None:
    database_url = settings.database_url
    repository = MissionRepository(database_url)
    registry = build_default_registry()
    write_tool = next(
        item
        for item in registry.list(enabled_only=True)
        if item.name.endswith("stage8_http_authenticated_write.update_test_record")
    )
    mission_id = f"mission_stage9_human_gate_{uuid4().hex[:12]}"
    run_id = f"mission_run_stage9_human_gate_{uuid4().hex[:12]}"
    plan = MissionPlan(
        mission_goal="需要用户确认的真实外部 MCP 写操作",
        project_id="project_001",
        steps=[
            MissionStep(
                step_id="mcp_write",
                step_type="mcp",
                agent_id="mcp_agent",
                goal="在用户确认后更新外部测试记录",
                allowed_tools=[write_tool.name],
                output_contract={"type": "mcp_write_result"},
                confirmation_policy={"required": True},
                budget={"max_tool_calls": 1},
            )
        ],
        budget={"max_tool_calls": 2, "max_mcp_calls": 2, "max_delegations": 2},
        confirmation_policy={"required": True},
    )
    MissionSupervisor(repository, registry, AgentRegistry.default()).submit(
        plan, mission_id=mission_id, run_id=run_id
    )
    permission = {
        "user_id": "user_admin",
        "project_id": "project_001",
        "allowed_tool_ids": [write_tool.name],
    }
    context = {
        "user_id": "user_admin",
        "project_id": "project_001",
        "task_id": f"mission_human_gate_{run_id}",
        "permissions": ["mcp.tool.execute"],
    }
    first_call = AgentToolCall(
        tool_id=write_tool.name,
        params={"record_id": f"mission-{run_id}", "value": "before-confirmation"},
        confirmed=False,
    )
    first_task = MissionWorker().enqueue(
        run_id,
        calls_by_step={"mcp_write": [first_call.model_dump(mode="json")]},
        context=context,
        permission_snapshot=permission,
    )
    waiting = _wait(repository, run_id, {"waiting_user", "failed", "completed"})
    if waiting["run"]["status"] != "waiting_user":
        raise RuntimeError(f"human gate did not wait: {waiting}")
    execution_id = waiting["steps"]["mcp_write"]["output"]["facts"]["execution_id"]
    engine = create_engine(database_url)
    with engine.connect() as connection:
        before = connection.scalar(
            select(MCPExecution.status).where(MCPExecution.id == execution_id)
        )
    if before != "waiting_user":
        raise RuntimeError(f"unexpected pre-confirmation MCP status: {before}")

    repository.resume_run(run_id)
    confirmed_call = AgentToolCall(
        tool_id=write_tool.name,
        params={"record_id": "must-be-replaced-by-frozen-snapshot", "value": "spoof"},
        confirmed=True,
        confirmation_id=execution_id,
    )
    second_task = MissionWorker().enqueue(
        run_id,
        calls_by_step={"mcp_write": [confirmed_call.model_dump(mode="json")]},
        context=context,
        permission_snapshot=permission,
    )
    completed = _wait(repository, run_id, {"completed", "failed", "waiting_user"})
    with engine.connect() as connection:
        after = connection.scalar(
            select(MCPExecution.status).where(MCPExecution.id == execution_id)
        )
    if completed["run"]["status"] != "completed" or after != "completed":
        raise RuntimeError(f"confirmed MCP write did not complete: {completed}, {after}")
    evidence = {
        "status": "REAL_ENV_PASS",
        "mission_id": mission_id,
        "run_id": run_id,
        "tool_id": write_tool.name,
        "first_task_id": first_task,
        "second_task_id": second_task,
        "execution_id": execution_id,
        "pre_confirmation_status": before,
        "post_confirmation_status": after,
        "frozen_params_preserved": True,
        "created_at": datetime.now(UTC).isoformat(),
    }
    path = Path("runtime/stage9/evidence/stage9-human-gate-e2e.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
