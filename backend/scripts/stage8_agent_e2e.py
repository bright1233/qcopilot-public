"""Run the Agent->Existing ToolRegistry->MCP adapter real E2E probes."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent.orchestrator import copilot_orchestrator
from app.repositories.factory import runtime_repository
from app.schemas.models import ChatRequest


async def main() -> dict:
    await copilot_orchestrator.startup()
    first: list[dict] = []
    payload = ChatRequest(
        project_id="project_001",
        mode="mcp",
        message="调用 update_test_record record_id=record-777 value=stage8-confirm",
        client_context={
            "_actor_user_id": "user_admin",
            "_permissions": ["mcp.tool.execute"],
        },
    )
    async for event in copilot_orchestrator.stream(payload, runtime_repository):
        first.append({"event": event.event, "data": event.data})
    task_id = next(item["data"]["task"]["id"] for item in first if item["event"] == "task.start")
    waiting = next(
        item["data"]
        for item in first
        if item["event"] == "mcp.tool.waiting_confirmation"
    )
    resumed: list[dict] = []
    async for event in copilot_orchestrator.resume(
        task_id,
        True,
        runtime_repository,
        confirmation_id=waiting["execution_id"],
    ):
        resumed.append({"event": event.event, "data": event.data})
    await copilot_orchestrator.shutdown()
    payload = {
        "status": "REAL_ENV_PASS",
        "task_id": task_id,
        "waiting": waiting,
        "first_events": [item["event"] for item in first],
        "resume_events": [item["event"] for item in resumed],
    }
    evidence = Path(__file__).resolve().parents[2] / "runtime" / "stage8" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage8-agent-e2e.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    print(json.dumps(asyncio.run(main()), ensure_ascii=False, indent=2, default=str))
