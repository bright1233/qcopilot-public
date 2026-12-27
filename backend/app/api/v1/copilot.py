from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.core.exceptions import PermissionDeniedError
from app.core.security import get_current_user, has_project_read_access
from app.repositories.factory import runtime_repository
from app.schemas.models import ChatRequest
from app.services.copilot import stream_copilot

router = APIRouter()


@router.post("/chat/stream", summary="Stream controlled Copilot events")
async def chat_stream(
    payload: ChatRequest,
    _request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    if not has_project_read_access(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    actor = str(user["id"])
    permissions = list(user.get("permissions", []))
    can_manage_history = "*" in permissions or "conversation.history.manage" in permissions
    if payload.conversation_id:
        conversation = runtime_repository.get_conversation(payload.conversation_id)
        if conversation is not None and (
            conversation.get("project_id") != payload.project_id
            or (not can_manage_history and conversation.get("user_id") != actor)
        ):
            raise PermissionDeniedError(detail={"conversation_id": payload.conversation_id})
    if "*" in permissions:
        permissions.extend(["mcp.tool.execute", "mcp.resource.read"])
    payload = payload.model_copy(
        update={
            "client_context": {
                **payload.client_context,
                "_actor_user_id": actor,
                "_permissions": permissions,
            }
        }
    )
    return StreamingResponse(
        stream_copilot(payload, runtime_repository),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
