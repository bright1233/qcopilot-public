from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.algorithm.catalog import (
    AlgorithmConflictError,
    AlgorithmNotFoundError,
    AlgorithmValidationError,
    algorithm_catalog,
)
from app.algorithm.imports import algorithm_import_drafts
from app.algorithm.providers import QGISProcessProvider, provider_registry
from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.core.response import ApiEnvelope, success
from app.core.security import get_current_user, require_permission
from app.db.session import get_db
from app.workflow.contracts import build_algorithm_spec

router = APIRouter()


class AlgorithmRegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=255)
    description: str = ""
    category: str = Field(min_length=1, max_length=64)
    runtime_tool_name: str | None = Field(default=None, max_length=128)
    provider: str = Field(default="python", max_length=64)
    source_algorithm_id: str | None = Field(default=None, max_length=255)
    provider_version: str | None = Field(default=None, max_length=64)
    license: str | None = Field(default=None, max_length=128)
    documentation_url: str | None = Field(default=None, max_length=1024)
    execution_queue: str = Field(default="gis.default", max_length=128)
    aliases: list[str] = Field(default_factory=list)
    scenario_tags: list[str] = Field(default_factory=list)
    version: str = Field(default="v1", min_length=2, max_length=32)
    input_ports: list[dict[str, Any]] = Field(default_factory=list)
    output_ports: list[dict[str, Any]] = Field(default_factory=list)
    parameter_schema: dict[str, Any] = Field(default_factory=dict)
    supported_geometry_types: list[str] = Field(default_factory=list)
    supported_crs_modes: list[str] = Field(default_factory=list)
    execution_backend: str = "local"
    risk_level: str = "low"
    side_effect_level: str = "creates_artifact"
    idempotent: bool = True
    estimated_cost_class: str = "cpu_light"
    resource_class: str = "cpu_light"
    required_permissions: list[str] = Field(default_factory=list)
    handler: str = Field(min_length=1, max_length=255)
    tags: list[str] = Field(default_factory=list)
    source_type: str = "custom"
    visibility: str = "private"


class ProviderImportDraftRequest(BaseModel):
    source_algorithm_id: str = Field(min_length=1, max_length=255)
    suggested_name: str | None = Field(default=None, min_length=1, max_length=128)


def _provider(provider_name: str):
    settings = get_settings()
    if provider_name == "qgis":
        if not settings.qgis_process_executable:
            raise HTTPException(
                status_code=503, detail="QGIS discovery executable is not configured"
            )
        return QGISProcessProvider(settings.qgis_process_executable)
    try:
        return provider_registry.get(provider_name)
    except KeyError as exc:
        raise NotFoundError("algorithm provider not found", {"provider": provider_name}) from exc


def _flat(item: dict[str, Any]) -> dict[str, Any]:
    definition = dict(item.get("definition") or {})
    return {
        **definition,
        "id": item["id"],
        "name": item["name"],
        "label": item["label"],
        "description": item["description"],
        "category": item["category"],
        "scenario_tags": item.get("scenario_tags", definition.get("scenario_tags", [])),
        "source_type": item["source_type"],
        "owner_id": item["owner_id"],
        "visibility": item["visibility"],
        "current_version": item["current_version"],
        "version": item["version"],
        "status": item["status"],
        "published": item["published"],
        "enabled": item["enabled"],
        "validation_status": item["validation_status"],
        "validation_result": item["validation_result"],
        "runtime_requirements": item["runtime_requirements"],
        "schema_fingerprint": item["schema_fingerprint"],
        "created_by": item["created_by"],
        "created_at": item["created_at"],
        "updated_at": item["updated_at"],
        "published_at": item["published_at"],
    }


@router.get("", response_model=ApiEnvelope[dict], summary="List algorithm catalog")
async def list_algorithms(
    request: Request,
    query: str = "",
    category: str | None = None,
    status: str | None = None,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "algorithm.read")
    values = [
        _flat(item)
        for item in algorithm_catalog.list(
            query=query,
            category=category,
            status=status,
            actor_id=str(user["id"]),
            permissions=set(user.get("permissions", [])),
        )
    ]
    return success(
        request,
        {
            "items": values,
            "total": len(values),
            "categories": sorted({str(item["category"]) for item in values}),
            "statuses": sorted({str(item["status"]) for item in values}),
        },
    )


@router.get(
    "/providers", response_model=ApiEnvelope[list[dict]], summary="List algorithm providers"
)
async def list_algorithm_providers(
    request: Request,
    discover: bool = Query(default=False),
    query: str = Query(default=""),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    settings = get_settings()
    """Return provider capabilities and optionally a read-only QGIS count.

    Discovery never registers or enables an algorithm. It is a catalog source
    probe used by the review UI before a trusted handler is selected.
    """
    require_permission(user, "algorithm.read")
    values = provider_registry.capabilities()
    if settings.qgis_process_executable:
        provider = QGISProcessProvider(settings.qgis_process_executable)
        capability = provider.capability()
        item = capability.__dict__.copy()
        if discover and capability.available:
            algorithms = provider.list_algorithms(query)
            item["algorithm_count"] = len(algorithms)
            item["sample_algorithm_ids"] = [entry.source_algorithm_id for entry in algorithms[:20]]
            item["capability"] = provider.capability().__dict__
        values.append(item)
    return success(request, values)


@router.get(
    "/providers/{provider_name}/algorithms",
    response_model=ApiEnvelope[dict],
    summary="Discover provider algorithms",
)
async def discover_provider_algorithms(
    provider_name: str,
    request: Request,
    query: str = Query(default=""),
    limit: int = Query(default=100, ge=1, le=500),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "algorithm.read")
    provider = _provider(provider_name)
    capability = provider.capability()
    if not capability.available:
        raise HTTPException(status_code=503, detail=capability.reason or "provider unavailable")
    values = provider.list_algorithms(query)[:limit]
    return success(
        request,
        {
            "provider": capability.__dict__,
            "items": [
                {key: value for key, value in asdict(item).items() if key != "raw_metadata"}
                for item in values
            ],
            "total": len(values),
        },
    )


@router.get(
    "/providers/{provider_name}/describe",
    response_model=ApiEnvelope[dict],
    summary="Describe a provider algorithm",
)
async def describe_provider_algorithm(
    provider_name: str,
    request: Request,
    source_algorithm_id: str = Query(min_length=1, max_length=255),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "algorithm.read")
    provider = _provider(provider_name)
    try:
        algorithm = provider.describe_algorithm(source_algorithm_id)
    except (KeyError, ValueError) as exc:
        raise NotFoundError(
            "provider algorithm not found",
            {"provider": provider_name, "source_algorithm_id": source_algorithm_id},
        ) from exc
    return success(request, asdict(algorithm))


@router.post(
    "/providers/{provider_name}/imports",
    response_model=ApiEnvelope[dict],
    summary="Create a non-executable provider import draft",
)
async def create_provider_import_draft(
    provider_name: str,
    payload: ProviderImportDraftRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
):
    require_permission(user, "algorithm.manage")
    provider = _provider(provider_name)
    try:
        algorithm = provider.describe_algorithm(payload.source_algorithm_id)
    except (KeyError, ValueError) as exc:
        raise NotFoundError(
            "provider algorithm not found",
            {"provider": provider_name, "source_algorithm_id": payload.source_algorithm_id},
        ) from exc
    item = algorithm_import_drafts.create(
        session,
        algorithm,
        owner_id=str(user["id"]),
        suggested_name=payload.suggested_name,
    )
    return success(request, item, "provider import draft created")


@router.get(
    "/provider-imports",
    response_model=ApiEnvelope[dict],
    summary="List provider import drafts",
)
async def list_provider_import_drafts(
    request: Request,
    provider: str | None = Query(default=None),
    status: str | None = Query(default=None),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
    session: Session = Depends(get_db),  # noqa: B008
):
    require_permission(user, "algorithm.manage")
    values = algorithm_import_drafts.list(session, provider=provider, status=status)
    return success(request, {"items": values, "total": len(values)})


@router.get("/{algorithm_id}", response_model=ApiEnvelope[dict], summary="Get algorithm detail")
async def get_algorithm(
    algorithm_id: str,
    request: Request,
    version: str | None = Query(default=None),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "algorithm.read")
    try:
        return success(
            request,
            _flat(
                algorithm_catalog.get(
                    algorithm_id,
                    version,
                    actor_id=str(user["id"]),
                    permissions=set(user.get("permissions", [])),
                )
            ),
        )
    except AlgorithmNotFoundError as exc:
        raise NotFoundError(
            "algorithm not found", {"algorithm_id": algorithm_id, "version": version}
        ) from exc


@router.get(
    "/{algorithm_id}/schema",
    response_model=ApiEnvelope[dict],
    summary="Get the versioned algorithm/tool contract",
)
async def get_algorithm_schema(
    algorithm_id: str,
    request: Request,
    version: str | None = Query(default=None),
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    """Return the UI/Agent contract without exposing executor internals."""

    require_permission(user, "algorithm.read")
    try:
        item = algorithm_catalog.get(
            algorithm_id,
            version,
            actor_id=str(user["id"]),
            permissions=set(user.get("permissions", [])),
        )
    except AlgorithmNotFoundError as exc:
        raise NotFoundError(
            "algorithm not found", {"algorithm_id": algorithm_id, "version": version}
        ) from exc
    return success(request, build_algorithm_spec(item).model_dump(mode="json"))


@router.get(
    "/{algorithm_id}/audit",
    response_model=ApiEnvelope[list[dict]],
    summary="List algorithm audit events",
)
async def list_algorithm_audit(
    algorithm_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "algorithm.read")
    try:
        algorithm_catalog.get(
            algorithm_id,
            actor_id=str(user["id"]),
            permissions=set(user.get("permissions", [])),
        )
    except AlgorithmNotFoundError as exc:
        raise NotFoundError("algorithm not found", {"algorithm_id": algorithm_id}) from exc
    return success(request, algorithm_catalog.audit(algorithm_id))


@router.post("", response_model=ApiEnvelope[dict], summary="Register algorithm draft")
async def register_algorithm(
    payload: AlgorithmRegisterRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "algorithm.manage")
    try:
        item = algorithm_catalog.register(payload.model_dump(), actor_id=user["id"])
    except AlgorithmConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AlgorithmValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.result) from exc
    return success(request, _flat(item), "algorithm draft registered")


@router.post(
    "/{algorithm_id}/versions/{version}/validate",
    response_model=ApiEnvelope[dict],
    summary="Validate algorithm contract",
)
async def validate_algorithm(
    algorithm_id: str,
    version: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "algorithm.manage")
    try:
        item = algorithm_catalog.get(algorithm_id, version)
        result = algorithm_catalog.validate(item["definition"])
        return success(request, {"algorithm": _flat(item), "validation": result})
    except AlgorithmNotFoundError as exc:
        raise NotFoundError(
            "algorithm not found", {"algorithm_id": algorithm_id, "version": version}
        ) from exc
    except AlgorithmValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.result) from exc


@router.post(
    "/{algorithm_id}/versions/{version}/publish",
    response_model=ApiEnvelope[dict],
    summary="Publish algorithm version",
)
async def publish_algorithm(
    algorithm_id: str,
    version: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "algorithm.manage")
    try:
        item = algorithm_catalog.publish(algorithm_id, version, actor_id=user["id"])
    except AlgorithmNotFoundError as exc:
        raise NotFoundError(
            "algorithm not found", {"algorithm_id": algorithm_id, "version": version}
        ) from exc
    except AlgorithmValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.result) from exc
    return success(request, _flat(item), "algorithm version published")


@router.post(
    "/{algorithm_id}/versions/{version}/disable",
    response_model=ApiEnvelope[dict],
    summary="Disable algorithm version",
)
async def disable_algorithm(
    algorithm_id: str,
    version: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "algorithm.manage")
    try:
        item = algorithm_catalog.disable(algorithm_id, version, actor_id=user["id"])
    except AlgorithmNotFoundError as exc:
        raise NotFoundError(
            "algorithm not found", {"algorithm_id": algorithm_id, "version": version}
        ) from exc
    return success(request, _flat(item), "algorithm version disabled")
