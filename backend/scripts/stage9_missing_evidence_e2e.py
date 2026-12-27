"""Real Mission missing-evidence gate; no fabricated fallback is accepted."""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.mission.agents import AgentRegistry  # noqa: E402
from app.mission.plan import MissionPlan, MissionStep  # noqa: E402
from app.mission.runtime import MissionRepository  # noqa: E402
from app.mission.specialized import AgentToolCall  # noqa: E402
from app.mission.supervisor import MissionSupervisor  # noqa: E402
from app.mission.worker import MissionWorker  # noqa: E402
from app.tools.registry import build_default_registry  # noqa: E402


def main() -> None:
    repository = MissionRepository(settings.database_url)
    registry = build_default_registry()
    mission_id = f"mission_stage9_missing_{uuid4().hex[:12]}"
    run_id = f"mission_run_stage9_missing_{uuid4().hex[:12]}"
    plan = MissionPlan(
        mission_goal="检索不存在的知识库时必须显式报告证据不足",
        project_id="project_001",
        steps=[
            MissionStep(
                step_id="knowledge",
                step_type="knowledge",
                agent_id="knowledge_agent",
                goal="从不存在的知识库检索证据",
                allowed_tools=["rag.search"],
                output_contract={"type": "citation_evidence"},
                evidence_policy={"required_refs": ["rag_citation"]},
                budget={"max_tool_calls": 1},
            )
        ],
        budget={"max_tool_calls": 1, "max_delegations": 1},
    )
    MissionSupervisor(repository, registry, AgentRegistry.default()).submit(
        plan, mission_id=mission_id, run_id=run_id
    )
    task_id = MissionWorker().enqueue(
        run_id,
        calls_by_step={
            "knowledge": [
                AgentToolCall(
                    tool_id="rag.search",
                    params={
                        "query": "不存在的灾害证据",
                        "knowledge_base_ids": [f"kb_missing_{run_id}"],
                        "top_k": 5,
                    },
                ).model_dump(mode="json")
            ]
        },
        context={
            "user_id": "user_admin",
            "project_id": "project_001",
            "task_id": f"mission_missing_{run_id}",
            "permissions": [f"knowledge_base:kb_missing_{run_id}"],
        },
        permission_snapshot={
            "user_id": "user_admin",
            "project_id": "project_001",
            "allowed_tool_ids": ["rag.search"],
        },
    )
    deadline = time.time() + 60
    snapshot = repository.get_run_snapshot(run_id)
    while time.time() < deadline:
        snapshot = repository.get_run_snapshot(run_id)
        if snapshot and snapshot["run"]["status"] in {
            "completed",
            "failed",
            "waiting_user",
        }:
            break
        time.sleep(1)
    if not snapshot or snapshot["run"]["status"] != "waiting_user":
        raise RuntimeError(f"missing evidence was not gated: {snapshot}")
    output = snapshot["steps"]["knowledge"]["output"]
    if not output.get("missing_information"):
        raise RuntimeError(f"missing evidence detail was lost: {output}")
    evidence = {
        "status": "REAL_ENV_PASS",
        "mission_id": mission_id,
        "run_id": run_id,
        "celery_task_id": task_id,
        "final_status": snapshot["run"]["status"],
        "missing_information": output["missing_information"],
        "fabricated_facts": output.get("facts", {}),
        "created_at": datetime.now(UTC).isoformat(),
    }
    path = Path("runtime/stage9/evidence/stage9-missing-evidence-e2e.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
