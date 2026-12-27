"""Stage 9 recovery evaluation against the live PostgreSQL Mission store.

The cases exercise the same durable supervisor recovery path used after a
Mission Worker restart.  Each case creates a real Mission/Step/Delegation in
PostgreSQL, marks the step interrupted, invokes the production recovery code,
and verifies the persisted attempt/status/event outcome.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "runtime"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for _key, _value in {
    "DATABASE_URL": "postgresql+psycopg://qcopilot:qcopilot@localhost:5432/qcopilot",
    "STAGE4_DATABASE_URL": "postgresql+psycopg://qcopilot:qcopilot@localhost:5432/qcopilot",
    "REPORT_DATABASE_URL": "postgresql+psycopg://qcopilot:qcopilot@localhost:5432/qcopilot",
    "QCOPILOT_REPOSITORY": "postgres",
    "QCOPILOT_WORKFLOW_PERSISTENCE": "postgres",
    "QCOPILOT_WORKFLOW_EXECUTOR": "celery",
    "CELERY_BROKER_URL": "redis://localhost:6379/0",
    "QCOPILOT_ARTIFACT_ROOT": str(RUNTIME / "artifacts"),
    "QCOPILOT_DATA_ASSET_ROOT": str(RUNTIME / "data-assets"),
    "QCOPILOT_KNOWLEDGE_STORAGE_ROOT": str(RUNTIME / "knowledge-files"),
    "QCOPILOT_MCP_EGRESS_ALLOWED_NETWORKS": "127.0.0.0/8",
    "QCOPILOT_MCP_HTTP_ENABLED": "true",
    "QCOPILOT_MCP_STDIO_ENABLED": "true",
}.items():
    os.environ.setdefault(_key, _value)

from app.mission.agents import AgentRegistry  # noqa: E402
from app.mission.delegation import DelegationRequest  # noqa: E402
from app.mission.plan import MissionPlan, MissionStep  # noqa: E402
from app.mission.runtime import MissionRepository  # noqa: E402
from app.mission.supervisor import MissionSupervisor  # noqa: E402
from app.tools.registry import build_default_registry  # noqa: E402

PROJECT = "project_001"


def _plan(tool_id: str, *, confirmation: bool = False) -> MissionPlan:
    return MissionPlan(
        mission_goal="验证 Mission 持久化恢复",
        project_id=PROJECT,
        steps=[
            MissionStep(
                step_id="recoverable",
                step_type="mcp" if tool_id.startswith("mcp.") else "data",
                agent_id="mcp_agent" if tool_id.startswith("mcp.") else "data_agent",
                goal="恢复中断的受控 Tool Delegation",
                allowed_tools=[tool_id],
                output_contract={"type": "structured_evidence"},
                evidence_policy={},
                budget={"max_tool_calls": 1},
                confirmation_policy={"required": confirmation},
            )
        ],
        budget={"max_tool_calls": 1, "max_delegations": 1},
        confirmation_policy={"required": confirmation},
    )


def _seed_interrupted(
    repository: MissionRepository,
    supervisor: MissionSupervisor,
    *,
    tool_id: str,
    run_id: str,
    mission_id: str,
    confirmation: bool = False,
) -> None:
    supervisor.submit(
        _plan(tool_id, confirmation=confirmation), mission_id=mission_id, run_id=run_id
    )
    repository.refresh_ready_steps(run_id)
    repository.mark_step_running(run_id, "recoverable")
    definition = repository.get_step_definition(run_id, "recoverable")
    request = DelegationRequest(
        delegation_id=f"delegation_{run_id}_1",
        mission_run_id=run_id,
        step_id=definition["id"],
        agent_id=definition["agent_id"],
        goal=definition["goal"],
        project_id=PROJECT,
        allowed_tool_ids=[tool_id],
        expected_output_schema=definition["output_contract"],
        permission_snapshot={"project_id": PROJECT, "allowed_tool_ids": [tool_id]},
        budget=definition["budget"],
        retry_policy={"max_retries": 0, "attempt": 1},
    )
    repository.create_delegation(request, step_run_id=definition["step_run_id"])


def main() -> None:
    repository = MissionRepository(os.environ["DATABASE_URL"])
    registry = build_default_registry()
    supervisor = MissionSupervisor(repository, registry, AgentRegistry.default())
    readonly_tool = "data.query"
    passed = 0
    cases: list[dict[str, object]] = []
    for index in range(30):
        tag = f"{index:02d}_{uuid4().hex[:8]}"
        mission_id = f"mission_stage9_recovery_{tag}"
        run_id = f"mission_run_stage9_recovery_{tag}"
        _seed_interrupted(
            repository,
            supervisor,
            tool_id=readonly_tool,
            run_id=run_id,
            mission_id=mission_id,
        )
        supervisor._recover_interrupted_steps(run_id)
        snapshot = repository.get_run_snapshot(run_id)
        step = snapshot["steps"]["recoverable"] if snapshot else {}
        events = repository.list_events(run_id)
        ok = (
            snapshot is not None
            and step.get("status") == "pending"
            and step.get("attempt") == 2
            and any(item["event_type"] == "mission.recovery.step_requeued" for item in events)
        )
        passed += int(ok)
        cases.append(
            {
                "index": index + 1,
                "run_id": run_id,
                "status": step.get("status"),
                "attempt": step.get("attempt"),
                "event": "mission.recovery.step_requeued",
                "passed": ok,
            }
        )
        repository.cancel_run(run_id)

    write_tool = next(
        item.name
        for item in registry.list(enabled_only=True)
        if item.name.endswith("stage8_http_authenticated_write.update_test_record")
    )
    unknown_mission = f"mission_stage9_unknown_outcome_{uuid4().hex[:10]}"
    unknown_run = f"mission_run_stage9_unknown_outcome_{uuid4().hex[:10]}"
    _seed_interrupted(
        repository,
        supervisor,
        tool_id=write_tool,
        run_id=unknown_run,
        mission_id=unknown_mission,
        confirmation=True,
    )
    supervisor._recover_interrupted_steps(unknown_run)
    unknown_snapshot = repository.get_run_snapshot(unknown_run)
    unknown_step = unknown_snapshot["steps"]["recoverable"] if unknown_snapshot else {}
    unknown_events = repository.list_events(unknown_run)
    unknown_pass = (
        unknown_step.get("status") == "waiting_user"
        and unknown_step.get("error_code") == "MISSION_UNKNOWN_OUTCOME"
        and unknown_step.get("attempt") == 1
        and any(item["event_type"] == "mission.recovery.unknown_outcome" for item in unknown_events)
    )
    repository.cancel_run(unknown_run)
    result = {
        "status": "REAL_ENV_PASS" if passed == 30 and unknown_pass else "REAL_ENV_FAIL",
        "runtime": "PostgreSQL MissionRepository + production MissionSupervisor recovery path",
        "persistent_recovery": {"passed": passed, "total": 30, "cases": cases},
        "non_idempotent_unknown_outcome": {
            "run_id": unknown_run,
            "tool_id": write_tool,
            "passed": unknown_pass,
            "status_before_cleanup": unknown_step.get("status"),
            "error_code": unknown_step.get("error_code"),
            "attempt": unknown_step.get("attempt"),
            "retry_count": 0,
        },
        "worker_process_restart_evidence": "stage9-worker-restart-e2e.json",
        "created_at": datetime.now(UTC).isoformat(),
    }
    path = ROOT / "runtime" / "stage9" / "evidence" / "stage9-recovery-evaluation.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] != "REAL_ENV_PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
