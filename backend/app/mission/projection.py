"""Project terminal Mission results back to the originating Copilot task."""

from __future__ import annotations

from typing import Any

from app.core.config import Settings, get_settings
from app.mission.runtime import MissionRepository
from app.repositories.postgres import PostgresRepository


def _bounded_summary(snapshot: dict[str, Any]) -> str:
    """Build a small user-facing summary without copying Mission history."""

    summaries: list[str] = []
    for item in (snapshot.get("steps") or {}).values():
        output = item.get("output") or {}
        value = output.get("summary") or output.get("message")
        if isinstance(value, str) and value.strip():
            summaries.append(value.strip()[:800])
    if not summaries:
        return "跨域任务已完成，详细结果可在 Mission 运行记录中查看。"
    return "跨域任务已完成。\n" + "\n".join(f"- {item}" for item in summaries[:8])


def project_copilot_mission(
    repository: MissionRepository,
    run_id: str,
    *,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Project a terminal Mission state once, using the persisted source link.

    Mission remains the source of truth for the full run.  Only a bounded
    status, summary and run reference are written to the Copilot task.
    """

    snapshot = repository.get_run_snapshot(run_id)
    if snapshot is None:
        return None
    metadata = snapshot.get("mission", {}).get("metadata") or {}
    if metadata.get("source") != "copilot":
        return None
    copilot_task_id = str(metadata.get("copilot_task_id") or "")
    if not copilot_task_id:
        return None
    status = str(snapshot.get("run", {}).get("status") or "")
    if status not in {"completed", "failed", "cancelled"}:
        return None

    runtime_settings = settings or get_settings()
    copilot = PostgresRepository(runtime_settings.database_url, settings=runtime_settings)
    task = copilot.get_task(copilot_task_id)
    if task is None:
        return None
    existing_events = copilot.list_events(copilot_task_id)
    if any(
        item.get("event_type") == "mission.task.projected"
        and (item.get("data") or {}).get("run_id") == run_id
        for item in existing_events
    ):
        return task

    projected_status = "completed" if status == "completed" else status
    summary = (
        _bounded_summary(snapshot)
        if projected_status == "completed"
        else "跨域任务未完成，请查看 Mission 运行记录中的错误和恢复信息。"
    )
    updated = copilot.update_task(
        copilot_task_id,
        status=projected_status,
        progress=100 if projected_status == "completed" else int(task.get("progress") or 75),
        message=summary[:1000],
        agent_state={
            "mission_run_id": run_id,
            "mission_id": snapshot.get("run", {}).get("mission_id"),
            "mission_status": status,
            "projection_version": "mission-task-projection-v1",
        },
    )
    copilot.record_event(
        copilot_task_id,
        "mission.task.projected",
        {"run_id": run_id, "status": projected_status, "summary": summary[:1000]},
    )
    conversation_id = str(
        metadata.get("copilot_conversation_id")
        or task.get("conversation_id")
        or ""
    )
    if projected_status == "completed" and conversation_id:
        messages = copilot.list_messages(conversation_id)
        already_replied = any(
            item.get("task_id") == copilot_task_id and item.get("role") == "assistant"
            for item in messages
        )
        if not already_replied:
            copilot.add_message(
                conversation_id,
                copilot_task_id,
                "assistant",
                "text",
                summary,
                {"mission_run_id": run_id, "source": "mission_projection"},
                source_event_id=f"{copilot_task_id}:mission:{run_id}",
            )
    return updated

