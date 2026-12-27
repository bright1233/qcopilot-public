"""Deterministic conversation summary writer for the first memory release."""

from __future__ import annotations

from typing import Any

from app.memory.service import MemoryRepository


def build_conversation_summary(messages: list[dict[str, Any]], *, max_chars: int = 2_400) -> str:
    """Build a bounded, source-preserving summary without another LLM call.

    The summary is intentionally a compact transcript projection.  A future
    model summarizer can replace this function while retaining the same source
    sequence and version contract.
    """

    rows: list[str] = []
    for message in messages[-8:]:
        role_value = str(message.get("role") or "")
        message_type = str(message.get("message_type") or "text")
        if role_value not in {"user", "assistant"} or message_type != "text":
            continue
        role = "用户" if role_value == "user" else "助手"
        content = " ".join(str(message.get("content") or "").split())
        if not content:
            continue
        rows.append(f"{role}：{content[:600]}")
    return "\n".join(rows)[-max_chars:]


def persist_conversation_summary(
    repository: Any,
    memory_repository: MemoryRepository,
    *,
    project_id: str,
    conversation_id: str,
    user_id: str | None,
) -> dict[str, Any] | None:
    messages = repository.list_messages(conversation_id)
    if not messages:
        return None
    summary = build_conversation_summary(messages)
    if not summary:
        return None
    return memory_repository.upsert_conversation_summary(
        project_id=project_id,
        conversation_id=conversation_id,
        user_id=user_id,
        summary=summary,
        covered_message_sequence=max(int(item.get("sequence") or 0) for item in messages),
        source_message_ids=[str(item.get("id")) for item in messages[-8:] if item.get("id")],
    )


__all__ = ["build_conversation_summary", "persist_conversation_summary"]
