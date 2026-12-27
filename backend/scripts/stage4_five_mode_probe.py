"""Run the five explicit Copilot modes against the configured runtime.

This probe intentionally exercises the agent event contract instead of
asserting on presentation text.  It records only event names and short,
sanitised terminal summaries; prompts, credentials and provider responses are
not persisted.  Workflow planning is expected to stop at the confirmation
gate, while report mode may explain missing dependent sources.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from run_windows import load_env_file  # noqa: E402

PROJECT_ID = "project_001"
PERMISSIONS = [
    f"project:{PROJECT_ID}",
    "knowledge_base:kb_stage75_project_a",
    "data.query",
    "rag.search",
    "workflow.execute",
    "report.read",
]
CASES = (
    ("chat", "请用一句话解释什么是空间分析"),
    ("query", "统计化探样品数量"),
    ("rag", "隐蔽致灾因素包括哪些内容？"),
    ("workflow", "先裁剪 DEM，再计算坡度"),
    ("report", "生成边坡稳定性分析报告"),
)


async def _run_case(mode: str, message: str) -> dict[str, Any]:
    from app.agent.orchestrator import copilot_orchestrator  # noqa: PLC0415
    from app.repositories.factory import runtime_repository  # noqa: PLC0415
    from app.schemas.models import ChatRequest  # noqa: PLC0415

    events = []
    payload = ChatRequest(
        project_id=PROJECT_ID,
        mode=mode,
        message=message,
        client_context={
            "_actor_user_id": os.environ.get("E2E_USER_ID", "user_admin"),
            "_permissions": PERMISSIONS,
        },
    )
    async for event in copilot_orchestrator.stream(payload, runtime_repository):
        events.append(event)
    names = [event.event for event in events]
    terminal = [
        name
        for name in names
        if name in {"message.complete", "task.complete", "task.error", "user.confirmation.required"}
    ]
    if mode in {"chat", "query", "rag", "report"} and (
        "message.complete" not in names or "task.complete" not in names
    ):
        raise RuntimeError(f"{mode} did not complete: {terminal}")
    if mode == "workflow" and "user.confirmation.required" not in names:
        raise RuntimeError(f"workflow did not stop at confirmation gate: {terminal}")
    if "task.error" in names:
        raise RuntimeError(f"{mode} emitted task.error")
    return {
        "mode": mode,
        "events": names,
        "terminal": terminal,
        "has_query_evidence": "query.result" in names,
        "has_rag_citation": "rag.citation.ready" in names,
        "has_workflow_plan": "planner.result" in names,
        "confirmation_required": "user.confirmation.required" in names,
    }


async def run() -> dict[str, Any]:
    from app.agent.orchestrator import copilot_orchestrator  # noqa: PLC0415

    await copilot_orchestrator.startup()
    try:
        results = [await _run_case(mode, message) for mode, message in CASES]
    finally:
        await copilot_orchestrator.shutdown()
    payload = {
        "status": "passed",
        "project_id": PROJECT_ID,
        "modes": results,
        "assertions": {
            "chat_completed": any(
                item["mode"] == "chat" and "task.complete" in item["terminal"] for item in results
            ),
            "query_evidence_event": any(
                item["mode"] == "query" and item["has_query_evidence"] for item in results
            ),
            "rag_citation_event": any(
                item["mode"] == "rag" and item["has_rag_citation"] for item in results
            ),
            "workflow_confirmation_gate": any(
                item["mode"] == "workflow" and item["confirmation_required"] for item in results
            ),
            "report_completed": any(
                item["mode"] == "report" and "task.complete" in item["terminal"] for item in results
            ),
        },
    }
    evidence = Path(__file__).resolve().parents[2] / "runtime" / "stage4" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "stage4-five-mode-probe.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--env-file",
        default=str(BACKEND_ROOT / ".env"),
        help="dotenv file loaded before importing the application settings",
    )
    args = parser.parse_args()
    load_env_file(args.env_file)
    if hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    print(json.dumps(asyncio.run(run()), ensure_ascii=True, indent=2))
