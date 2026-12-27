from fastapi import APIRouter, Request

from app.algorithm.catalog import algorithm_catalog
from app.core.exceptions import NotFoundError
from app.core.response import ApiEnvelope, success

router = APIRouter()


@router.get("", response_model=ApiEnvelope[list[dict]], summary="List enabled GIS tools")
async def list_gis_tools(request: Request, query: str = ""):
    values = []
    for item in algorithm_catalog.list(query=query, status="published", public_only=True):
        if not item["enabled"]:
            continue
        definition = dict(item.get("definition") or {})
        values.append(
            {
                **definition,
                "id": item["id"],
                "catalog_status": item["status"],
                "runtime_status": item["runtime_requirements"].get("runtime_status", {}),
            }
        )
    return success(request, values)


@router.get(
    "/{tool_name:path}", response_model=ApiEnvelope[dict], summary="Get GIS tool definition"
)
async def get_gis_tool(tool_name: str, request: Request):
    try:
        item = algorithm_catalog.get(tool_name, public_only=True)
        if not item["enabled"]:
            raise KeyError(tool_name)
        definition = {**item["definition"], "id": item["id"], "catalog_status": item["status"]}
    except KeyError as exc:
        raise NotFoundError("GIS tool not found", {"tool_name": tool_name}) from exc
    return success(request, definition)
