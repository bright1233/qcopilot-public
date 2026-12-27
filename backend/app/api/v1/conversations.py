from typing import Any

from fastapi import APIRouter, Depends, Request

from app.core.exceptions import PermissionDeniedError
from app.core.response import success
from app.core.security import get_current_user, has_project_read_access
from app.repositories.factory import runtime_repository
from app.schemas.models import ConversationUpdate

router = APIRouter()


def _history_scope(user: dict[str, Any]) -> str | None:
    """Return the owner filter for personal history."""

    permissions = set(user.get("permissions", []))
    return None if {"*", "conversation.history.manage"} & permissions else str(user["id"])


def _conversation(conversation_id: str, user: dict[str, Any]) -> dict[str, Any]:
    conversation = runtime_repository.get_conversation(
        conversation_id, user_id=_history_scope(user)
    )
    if conversation is None:
        raise PermissionDeniedError(detail={"conversation_id": conversation_id})
    if not has_project_read_access(user, str(conversation.get("project_id", ""))):
        raise PermissionDeniedError(detail={"project_id": conversation.get("project_id")})
    return conversation


def _conversation_tasks(conversation: dict[str, Any], user: dict[str, Any]) -> list[dict]:
    list_for_conversation = getattr(runtime_repository, "list_tasks_for_conversation", None)
    if callable(list_for_conversation):
        tasks = list_for_conversation(conversation["id"], _history_scope(user))
    else:
        tasks = [
            task
            for task in runtime_repository.list_tasks(user_id=_history_scope(user))
            if task.get("conversation_id") == conversation["id"]
        ]
    if any(
        task.get("project_id") != conversation.get("project_id")
        or not task.get("project_id")
        or not has_project_read_access(user, task["project_id"])
        for task in tasks
    ):
        raise PermissionDeniedError(detail={"conversation_id": conversation["id"]})
    return tasks


def _conversation_snapshot(conversation_id: str, user: dict[str, Any]) -> dict[str, Any]:
    conversation = _conversation(conversation_id, user)
    tasks = _conversation_tasks(conversation, user)
    events: list[dict[str, Any]] = []
    for task in tasks:
        for event in runtime_repository.list_events(task["id"], after_sequence=0):
            events.append(
                {
                    **event,
                    "conversation_id": conversation_id,
                    "task_id": task["id"],
                }
            )
    events.sort(key=lambda item: (item.get("created_at", ""), item.get("sequence", 0)))
    active_task = max(
        tasks,
        key=lambda item: item.get("updated_at") or item.get("created_at") or "",
        default=None,
    )
    return {
        "conversation": conversation,
        "messages": runtime_repository.list_messages(conversation_id),
        "tasks": tasks,
        "active_task": active_task,
        "events": events,
    }


@router.get("/{conversation_id}", summary="Get conversation summary")
async def get_conversation(
    conversation_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    conversation = _conversation(conversation_id, user)
    tasks = _conversation_tasks(conversation, user)
    return success(
        request,
        {
            **conversation,
            "task_count": len(tasks),
            "last_task": tasks[0] if tasks else None,
        },
    )


@router.get("/{conversation_id}/messages", summary="Get conversation messages")
async def get_conversation_messages(
    conversation_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    conversation = _conversation(conversation_id, user)
    tasks = _conversation_tasks(conversation, user)
    messages = runtime_repository.list_messages(conversation_id)
    return success(
        request,
        {
            "conversation_id": conversation_id,
            "items": messages
            or [
                {
                    "id": task["id"],
                    "role": "user",
                    "content": task.get("user_message", task.get("message", "")),
                    "task_id": task["id"],
                    "created_at": task.get("started_at"),
                }
                for task in tasks
            ],
        },
    )


@router.get("/{conversation_id}/snapshot", summary="Get a complete conversation snapshot")
async def get_conversation_snapshot(
    conversation_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    return success(request, _conversation_snapshot(conversation_id, user))


@router.patch("/{conversation_id}", summary="Update conversation")
async def update_conversation(
    conversation_id: str,
    payload: ConversationUpdate,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    _conversation(conversation_id, user)
    updated = runtime_repository.update_conversation(
        conversation_id,
        payload.model_dump(exclude_none=True),
        user_id=_history_scope(user),
    )
    if updated is None:
        raise PermissionDeniedError(detail={"conversation_id": conversation_id})
    return success(request, updated, "conversation updated")
