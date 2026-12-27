from __future__ import annotations

from typing import Any

from app.rag.engine import RagSearchRequest, rag_engine
from app.rag.retrieval.permissions import PermissionContext
from app.tools.schemas import ToolContext


async def rag_search_handler(params: dict[str, Any], context: ToolContext) -> dict[str, Any]:
    request = RagSearchRequest.model_validate(
        {
            **params,
            "project_id": params.get("project_id") or context.project_id,
            "conversation_id": params.get("conversation_id") or context.conversation_id,
            "task_id": params.get("task_id") or context.task_id,
        }
    )
    allowed_kbs = [
        item.split(":", 1)[1]
        for item in context.permissions
        if item.startswith("knowledge_base:") and ":" in item
    ]
    permission = PermissionContext(
        user_id=context.user_id or "unknown",
        project_id=request.project_id,
        allowed_knowledge_bases=allowed_kbs,
    )
    return (await rag_engine.search(request, permission=permission)).model_dump(mode="json")
