from __future__ import annotations

import importlib.util
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

from pydantic import BaseModel, Field

from app.runtime.capability import (
    CapabilityDescriptor,
    CapabilityDriftEvent,
    CapabilitySnapshot,
    CapabilityStatus,
    WorkerCapability,
    utc_now,
)


class _WorkerSpec(BaseModel):
    worker_id: str
    queue: str
    health_task: str | None = None
    capability_ids: list[str] = Field(default_factory=list)


_WORKER_SPECS = (
    _WorkerSpec(
        worker_id="gis.default",
        queue="gis.default",
        health_task="qcopilot.workflow.health",
        capability_ids=["gdal", "rasterio", "geopandas"],
    ),
    _WorkerSpec(
        worker_id="gis.qgis",
        queue="gis.qgis",
        health_task="qcopilot.workflow.qgis_health",
        capability_ids=["pyqgis", "qgis_native_buffer", "gdal"],
    ),
    _WorkerSpec(
        worker_id="report.default",
        queue="report.default",
        health_task="qcopilot.report.health",
        capability_ids=["report_docx", "report_pdf_optional"],
    ),
    _WorkerSpec(
        worker_id="report.render",
        queue="report.render",
        health_task="qcopilot.report.pdf_health",
        capability_ids=["report_pdf_optional"],
    ),
    _WorkerSpec(
        worker_id="mcp.local",
        queue="mcp.local",
        health_task="qcopilot.mcp.local.health",
        capability_ids=["mcp_stdio"],
    ),
    _WorkerSpec(
        worker_id="knowledge.default",
        queue="knowledge.default",
        health_task="qcopilot.knowledge.health",
        capability_ids=["knowledge_ingestion"],
    ),
)

# Most workers answer their health task immediately.  The QGIS provider
# bootstrap on Windows can take several seconds the first time the process is
# touched, so keep the short default while allowing that specific queue a
# bounded warm-up window.  Without this distinction /ready briefly reported a
# healthy QGIS worker as unavailable after a restart.
_HEALTH_RESULT_TIMEOUT_SECONDS = 3
_HEALTH_RESULT_TIMEOUTS = {"gis.qgis": 15}


class WorkerCapabilityRegistry:
    """Collect trusted Worker probes; configuration alone never means ready."""

    def __init__(self, celery_app: Any | None = None, *, cache_seconds: float = 5.0) -> None:
        self.celery_app = celery_app
        self.cache_seconds = cache_seconds
        self._snapshot: CapabilitySnapshot | None = None
        self._last_probe_monotonic = 0.0

    def _app(self) -> Any:
        if self.celery_app is not None:
            return self.celery_app
        from app.platform.jobs.celery_app import celery_app

        self.celery_app = celery_app
        return celery_app

    def probe(
        self,
        *,
        force: bool = False,
        capability_ids: set[str] | None = None,
    ) -> CapabilitySnapshot:
        if (
            not force
            and capability_ids is None
            and self._snapshot is not None
            and time.monotonic() - self._last_probe_monotonic < self.cache_seconds
        ):
            return self._snapshot
        checked_at = utc_now()
        descriptors = self._process_capabilities(checked_at)
        specs = tuple(
            spec
            for spec in _WORKER_SPECS
            if capability_ids is None
            or bool(set(spec.capability_ids).intersection(capability_ids))
        )
        workers: list[WorkerCapability] = []
        try:
            app = self._app()
            inspect = app.control.inspect(timeout=1)
            pings = inspect.ping() or {}
            active_queues = inspect.active_queues() or {}
        except Exception as exc:
            pings = {}
            active_queues = {}
            for spec in specs:
                workers.append(
                    WorkerCapability(
                        worker_name=spec.worker_id,
                        queue=spec.queue,
                        heartbeat=False,
                        status="unavailable",
                        reason=f"Celery inspect failed: {type(exc).__name__}",
                        capabilities=[
                            self._descriptor(
                                capability_id,
                                "worker",
                                spec.worker_id,
                                "unavailable",
                                checked_at,
                                source="worker_probe",
                            )
                            for capability_id in spec.capability_ids
                        ],
                    )
                )
            snapshot = CapabilitySnapshot(
                checked_at=checked_at, capabilities=descriptors, workers=workers
            )
            self._snapshot, self._last_probe_monotonic = snapshot, time.monotonic()
            return snapshot

        for spec in specs:
            worker_names = [
                name
                for name, queues in active_queues.items()
                if any(queue.get("name") == spec.queue for queue in queues)
            ]
            worker_name = sorted(worker_names)[0] if worker_names else spec.worker_id
            healthy = bool(worker_names and all(name in pings for name in worker_names))
            health: dict[str, Any] = {}
            reason: str | None = None
            if healthy and spec.health_task:
                try:
                    result = app.send_task(spec.health_task, queue=spec.queue)
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        value = pool.submit(
                            result.get,
                            timeout=_HEALTH_RESULT_TIMEOUTS.get(
                                spec.queue, _HEALTH_RESULT_TIMEOUT_SECONDS
                            ),
                            disable_sync_subtasks=False,
                        ).result()
                    health = value if isinstance(value, dict) else {"value": value}
                except Exception as exc:
                    healthy = False
                    reason = f"health probe failed: {type(exc).__name__}"
            elif not worker_names:
                reason = "no healthy worker consumes the configured queue"
            status = "ready" if healthy else "unavailable"
            capabilities = []
            for capability_id in spec.capability_ids:
                capability_available = healthy and self._health_capability_available(
                    capability_id, health
                )
                capabilities.append(
                    self._descriptor(
                        capability_id,
                        "worker",
                        spec.worker_id,
                        "available" if capability_available else "unavailable",
                        checked_at,
                        source="worker_probe",
                        version=self._version_for(capability_id, health),
                        details={
                            "queue": spec.queue,
                            "health": health,
                            "worker_names": worker_names,
                        },
                    )
                )
            workers.append(
                WorkerCapability(
                    worker_name=worker_name,
                    queue=spec.queue,
                    heartbeat=healthy,
                    status=status,
                    capabilities=capabilities,
                    health=health,
                    reason=reason,
                    last_probe_at=checked_at,
                )
            )
            descriptors.extend(capabilities)
        snapshot = CapabilitySnapshot(
            checked_at=checked_at, capabilities=descriptors, workers=workers
        )
        snapshot.drift_events = self._drift_events(snapshot)
        self._snapshot, self._last_probe_monotonic = snapshot, time.monotonic()
        return snapshot

    def probe_for_dispatch(self, capability_ids: set[str]) -> CapabilitySnapshot:
        """Get a real capability snapshot without joining from a solo Worker task.

        Celery's RPC result consumer cannot safely be synchronously joined by a
        running solo task. Dispatch therefore consumes the backend's live
        capability endpoint. Backend failure intentionally returns an empty
        snapshot so the dependency resolver fails closed.
        """

        try:
            from celery import current_task

            task_id = current_task.request.id
        except Exception:
            task_id = None
        if not task_id:
            return self.probe(force=True, capability_ids=capability_ids)
        endpoint = os.environ.get(
            "QCOPILOT_READINESS_URL", "http://127.0.0.1:8002/capability"
        )
        try:
            from urllib.request import Request

            headers = {}
            capability_token = os.environ.get("QCOPILOT_CAPABILITY_TOKEN", "")
            if capability_token:
                headers["X-QCopilot-Capability-Token"] = capability_token
            with urlopen(Request(endpoint, headers=headers), timeout=10) as response:
                payload = json.loads(response.read())
            snapshot = CapabilitySnapshot.model_validate(
                {
                    "checked_at": payload.get("checked_at") or utc_now(),
                    "capabilities": payload.get("capabilities", []),
                    "workers": payload.get("workers", []),
                }
            )
            return snapshot
        except (OSError, ValueError, TypeError, URLError):
            return CapabilitySnapshot(checked_at=utc_now())

    def _drift_events(self, current: CapabilitySnapshot) -> list[CapabilityDriftEvent]:
        if self._snapshot is None:
            return []
        previous = {
            (item.capability_id, item.scope_type, item.scope_id): item.status
            for item in self._snapshot.capabilities
        }
        return [
            CapabilityDriftEvent(
                capability_id=item.capability_id,
                scope_type=item.scope_type,
                scope_id=item.scope_id,
                previous_status=previous[key],
                current_status=item.status,
            )
            for item in current.capabilities
            if (key := (item.capability_id, item.scope_type, item.scope_id)) in previous
            and previous[key] != item.status
        ]

    def add_service_capability(
        self,
        snapshot: CapabilitySnapshot,
        capability_id: str,
        *,
        status: CapabilityStatus,
        scope_id: str,
        details: dict[str, Any] | None = None,
        version: str | None = None,
        optional: bool = False,
        required_for_platform: bool = False,
        source: str = "process_probe",
    ) -> CapabilityDescriptor:
        descriptor = CapabilityDescriptor(
            capability_id=capability_id,
            scope_type="service",
            scope_id=scope_id,
            status=status,
            version=version,
            details=details or {},
            source=source,  # type: ignore[arg-type]
            last_checked_at=snapshot.checked_at,
            optional=optional,
            required_for_platform=required_for_platform,
        )
        snapshot.capabilities = [
            item
            for item in snapshot.capabilities
            if not (
                item.capability_id == capability_id
                and item.scope_type == "service"
                and item.scope_id == scope_id
            )
        ]
        snapshot.capabilities.append(descriptor)
        return descriptor

    @staticmethod
    def _process_capabilities(checked_at: datetime) -> list[CapabilityDescriptor]:
        modules = {
            "gdal": "osgeo",
            "pyqgis": "qgis",
            "rasterio": "rasterio",
            "geopandas": "geopandas",
            "report_docx": "docx",
        }
        result: list[CapabilityDescriptor] = []
        for capability_id, module in modules.items():
            available = importlib.util.find_spec(module) is not None
            result.append(
                WorkerCapabilityRegistry._descriptor(
                    capability_id,
                    "process",
                    "fastapi",
                    "available" if available else "unavailable",
                    checked_at,
                    source="process_probe",
                    details={"module": module},
                )
            )
        return result

    @staticmethod
    def _descriptor(
        capability_id: str,
        scope_type: str,
        scope_id: str,
        status: CapabilityStatus,
        checked_at: datetime,
        *,
        source: str,
        version: str | None = None,
        details: dict[str, Any] | None = None,
        optional: bool = False,
    ) -> CapabilityDescriptor:
        return CapabilityDescriptor(
            capability_id=capability_id,
            scope_type=scope_type,  # type: ignore[arg-type]
            scope_id=scope_id,
            status=status,
            version=version,
            details=details or {},
            source=source,  # type: ignore[arg-type]
            last_checked_at=checked_at,
            optional=optional,
        )

    @staticmethod
    def _version_for(capability_id: str, health: dict[str, Any]) -> str | None:
        if capability_id == "pyqgis":
            return str(health.get("qgis_version")) if health.get("qgis_version") else None
        if capability_id == "report_docx":
            return "python-docx" if health.get("docx", health.get("postgres")) else None
        return None

    @staticmethod
    def _health_capability_available(capability_id: str, health: dict[str, Any]) -> bool:
        keys = {
            "gdal": "gdal",
            "rasterio": "rasterio",
            "geopandas": "geopandas",
            "pyqgis": "qgis",
            "qgis_native_buffer": "native_buffer",
            "report_docx": "docx",
            # The capability is optional at the platform level, but must not
            # be advertised as available until the renderer can actually
            # execute a conversion.
            "report_pdf_optional": "pdf_ready",
            "mcp_stdio": "stdio_enabled",
            "knowledge_ingestion": "pipeline",
        }
        key = keys.get(capability_id)
        return bool(health.get(key, True)) if key else True
