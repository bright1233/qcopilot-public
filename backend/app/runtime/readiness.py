from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.runtime.capability import CapabilitySnapshot
from app.runtime.dependencies import DependencyResolution, RuntimeDependencyResolver


class RuntimeReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runtime_id: str
    status: Literal["ready", "degraded", "unavailable", "disabled", "unknown"]
    required_capabilities: list[str] = Field(default_factory=list)
    selected_route: str | None = None
    missing_capabilities: list[str] = Field(default_factory=list)
    reason: str
    required_for_platform: bool = False
    checked_at: datetime


class RuntimeReadinessService:
    def __init__(self, snapshot: CapabilitySnapshot) -> None:
        self.snapshot = snapshot
        self.resolver = RuntimeDependencyResolver(snapshot)

    def evaluate(
        self,
        *,
        database_connected: bool,
        rabbitmq_connected: bool,
        storage_ready: bool,
        mcp_gateway_ready: bool,
        mcp_required_servers_ready: bool,
    ) -> dict[str, RuntimeReadiness]:
        runtime_caps = {
            "data_query": ["postgresql"],
            "rag": ["postgresql"],
            # The default GIS Worker executes the current vector/raster
            # contracts with GeoPandas/Rasterio.  Raw osgeo availability is a
            # separate scoped capability and must not make this route lie.
            "workflow": ["rasterio", "geopandas"],
            "workflow_qgis": ["qgis_native_buffer"],
            "report": ["report_docx"],
            "mcp": ["mcp_http"],
        }
        result: dict[str, RuntimeReadiness] = {}
        for runtime_id, required in runtime_caps.items():
            if runtime_id == "mcp":
                if not mcp_gateway_ready or not mcp_required_servers_ready:
                    result[runtime_id] = self._from_resolution(
                        runtime_id,
                        required,
                        None,
                        "MCP Gateway or required reviewed servers are unavailable",
                    )
                    continue
            resolution = self.resolver.resolve(required)
            result[runtime_id] = self._from_resolution(runtime_id, required, resolution)
        if not any(item.capability_id == "mcp_http" for item in self.snapshot.capabilities):
            result["mcp"] = self._from_resolution(
                "mcp", ["mcp_http"], None, "MCP HTTP capability has no trusted service probe"
            )
        if not database_connected:
            for runtime_id in ("data_query", "rag"):
                result[runtime_id] = self._from_resolution(
                    runtime_id,
                    runtime_caps[runtime_id],
                    None,
                    "PostgreSQL persistence is unavailable",
                )
        if not rabbitmq_connected:
            for runtime_id in ("workflow", "workflow_qgis", "report", "mcp"):
                if result[runtime_id].status == "ready":
                    result[runtime_id] = result[runtime_id].model_copy(
                        update={"status": "degraded", "reason": "RabbitMQ is unavailable"}
                    )
        if not storage_ready and result["workflow"].status == "ready":
            result["workflow"] = result["workflow"].model_copy(
                update={"status": "degraded", "reason": "Artifact storage is unavailable"}
            )
        return result

    def platform_status(
        self,
        *,
        database_connected: bool,
        rabbitmq_connected: bool,
        storage_ready: bool,
        mcp_required_servers_ready: bool,
    ) -> tuple[str, str]:
        required = {
            "postgresql": database_connected,
            "rabbitmq": rabbitmq_connected,
            "storage": storage_ready,
            "mcp": mcp_required_servers_ready,
        }
        missing = [key for key, value in required.items() if not value]
        if missing:
            return (
                "unavailable",
                f"required platform dependencies unavailable: {', '.join(missing)}",
            )
        return "ready", "all required platform dependencies have a healthy route"

    def _from_resolution(
        self,
        runtime_id: str,
        required: list[str],
        resolution: DependencyResolution | None,
        reason: str | None = None,
    ) -> RuntimeReadiness:
        if resolution is None:
            return RuntimeReadiness(
                runtime_id=runtime_id,
                status="unavailable",
                required_capabilities=required,
                missing_capabilities=required,
                reason=reason or "dependency resolver has no available route",
                required_for_platform=runtime_id in {"data_query"},
                checked_at=self.snapshot.checked_at,
            )
        return RuntimeReadiness(
            runtime_id=runtime_id,
            status=(
                "unavailable"
                if resolution.status == "waiting_dependency"
                else resolution.status
            ),
            required_capabilities=required,
            selected_route=resolution.selected_route,
            missing_capabilities=resolution.missing_capabilities,
            reason=resolution.reason,
            required_for_platform=runtime_id in {"data_query"},
            checked_at=resolution.checked_at,
        )
