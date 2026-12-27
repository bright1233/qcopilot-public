from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.runtime.capability import CapabilitySnapshot


class DependencyResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ready", "waiting_dependency", "unavailable", "unknown"]
    required_capabilities: list[str] = Field(default_factory=list)
    available_workers: list[str] = Field(default_factory=list)
    selected_route: str | None = None
    missing_capabilities: list[str] = Field(default_factory=list)
    reason: str
    checked_at: datetime
    evidence: list[dict[str, Any]] = Field(default_factory=list)


class RuntimeDependencyResolver:
    """Resolve capabilities to real healthy workers and queue routes."""

    ROUTES = {
        "gdal": "gis.default",
        "rasterio": "gis.default",
        "geopandas": "gis.default",
        "pyqgis": "gis.qgis",
        "qgis_native_buffer": "gis.qgis",
        "report_docx": "report.default",
        "report_pdf_optional": "report.render",
        "mcp_stdio": "mcp.local",
    }

    def __init__(self, snapshot: CapabilitySnapshot) -> None:
        self.snapshot = snapshot

    def resolve(
        self,
        required_capabilities: list[str] | tuple[str, ...],
        *,
        preferred_route: str | None = None,
    ) -> DependencyResolution:
        required = list(dict.fromkeys(required_capabilities))
        missing: list[str] = []
        routes: list[str] = []
        evidence: list[dict[str, Any]] = []
        available_workers: list[str] = []
        for capability_id in required:
            descriptors = self.snapshot.find(capability_id)
            route = preferred_route or self.ROUTES.get(capability_id)
            if route:
                routes.append(route)
                worker = next(
                    (
                        item
                        for item in self.snapshot.workers
                        if item.queue == route and item.status == "ready"
                    ),
                    None,
                )
                if worker:
                    available_workers.append(worker.worker_name)
                worker_capabilities = worker.capabilities if worker else [
                    item
                    for item in descriptors
                    if item.scope_type == "worker" and item.scope_id == route
                ]
                available = [
                    item
                    for item in worker_capabilities
                    if item.capability_id == capability_id and item.status == "available"
                ] if worker else []
            else:
                available = [item for item in descriptors if item.status == "available"]
            route_ready = (
                any(
                    item.queue == route and item.status == "ready"
                    for item in self.snapshot.workers
                )
                if route
                else True
            )
            if not available or not route_ready:
                missing.append(capability_id)
            evidence.append(
                {
                    "capability_id": capability_id,
                    "route": route,
                    "descriptors": [item.model_dump(mode="json") for item in descriptors],
                }
            )
        selected_route = preferred_route or (
            routes[0] if routes and len(set(routes)) == 1 else None
        )
        if missing:
            return DependencyResolution(
                status="waiting_dependency",
                required_capabilities=required,
                available_workers=list(dict.fromkeys(available_workers)),
                selected_route=selected_route,
                missing_capabilities=missing,
                reason=(
                    "required capability, healthy worker, queue route or fresh "
                    "probe is unavailable"
                ),
                checked_at=self.snapshot.checked_at,
                evidence=evidence,
            )
        return DependencyResolution(
            status="ready",
            required_capabilities=required,
            available_workers=list(dict.fromkeys(available_workers)),
            selected_route=selected_route,
            reason="all required capabilities have a healthy execution route",
            checked_at=self.snapshot.checked_at,
            evidence=evidence,
        )
