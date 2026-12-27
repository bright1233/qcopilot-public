from datetime import UTC, datetime

from app.runtime.capability import CapabilityDescriptor, CapabilitySnapshot, WorkerCapability
from app.runtime.dependencies import RuntimeDependencyResolver
from app.runtime.readiness import RuntimeReadinessService
from app.runtime.registry import WorkerCapabilityRegistry


def _snapshot(*, qgis: bool = True) -> CapabilitySnapshot:
    now = datetime.now(UTC)
    workers = [
        WorkerCapability(
            worker_name="gis.default@localhost",
            queue="gis.default",
            heartbeat=True,
            status="ready",
            health={"gdal": True, "rasterio": True, "geopandas": True},
        ),
        WorkerCapability(
            worker_name="gis.qgis@localhost",
            queue="gis.qgis",
            heartbeat=qgis,
            status="ready" if qgis else "unavailable",
        ),
    ]
    capabilities = [
        CapabilityDescriptor(
            capability_id="gdal",
            scope_type="worker",
            scope_id="gis.default",
            status="available",
            source="worker_probe",
        ),
        CapabilityDescriptor(
            capability_id="rasterio",
            scope_type="worker",
            scope_id="gis.default",
            status="available",
            source="worker_probe",
        ),
        CapabilityDescriptor(
            capability_id="geopandas",
            scope_type="worker",
            scope_id="gis.default",
            status="available",
            source="worker_probe",
        ),
        CapabilityDescriptor(
            capability_id="qgis_native_buffer",
            scope_type="worker",
            scope_id="gis.qgis",
            status="available" if qgis else "unavailable",
            source="worker_probe",
        ),
        CapabilityDescriptor(
            capability_id="postgresql",
            scope_type="service",
            scope_id="backend",
            status="available",
            source="process_probe",
        ),
        CapabilityDescriptor(
            capability_id="mcp_http",
            scope_type="service",
            scope_id="mcp.gateway",
            status="available",
            source="worker_probe",
        ),
        CapabilityDescriptor(
            capability_id="report_docx",
            scope_type="worker",
            scope_id="report.default",
            status="available",
            source="worker_probe",
        ),
    ]
    for worker in workers:
        worker.capabilities = [
            item
            for item in capabilities
            if item.scope_type == "worker" and item.scope_id == worker.queue
        ]
    return CapabilitySnapshot(checked_at=now, capabilities=capabilities, workers=workers)


def test_dependency_resolver_selects_scope_aware_route() -> None:
    resolution = RuntimeDependencyResolver(_snapshot()).resolve(["qgis_native_buffer"])
    assert resolution.status == "ready"
    assert resolution.selected_route == "gis.qgis"
    assert resolution.available_workers == ["gis.qgis@localhost"]


def test_dependency_resolver_waits_when_qgis_worker_is_down() -> None:
    resolution = RuntimeDependencyResolver(_snapshot(qgis=False)).resolve(["qgis_native_buffer"])
    assert resolution.status == "waiting_dependency"
    assert resolution.missing_capabilities == ["qgis_native_buffer"]


def test_resolver_does_not_promote_process_capability_to_worker_route() -> None:
    snapshot = _snapshot()
    next(
        item for item in snapshot.capabilities if item.capability_id == "gdal"
    ).status = "unavailable"
    snapshot.capabilities.append(
        CapabilityDescriptor(
            capability_id="gdal",
            scope_type="process",
            scope_id="fastapi",
            status="available",
            source="process_probe",
        )
    )
    resolution = RuntimeDependencyResolver(snapshot).resolve(["gdal"])
    assert resolution.status == "waiting_dependency"
    assert resolution.missing_capabilities == ["gdal"]


def test_runtime_readiness_keeps_base_platform_separate_from_qgis_runtime() -> None:
    service = RuntimeReadinessService(_snapshot(qgis=False))
    runtimes = service.evaluate(
        database_connected=True,
        rabbitmq_connected=True,
        storage_ready=True,
        mcp_gateway_ready=True,
        mcp_required_servers_ready=True,
    )
    assert runtimes["workflow"].status == "ready"
    assert runtimes["workflow_qgis"].status == "unavailable"
    platform_status, _ = service.platform_status(
        database_connected=True,
        rabbitmq_connected=True,
        storage_ready=True,
        mcp_required_servers_ready=True,
    )
    assert platform_status == "ready"


def test_worker_probe_uses_bounded_health_result_timeout() -> None:
    class FakeInspector:
        def ping(self):
            return {"gis.default@localhost": {"ok": "pong"}}

        def active_queues(self):
            return {"gis.default@localhost": [{"name": "gis.default"}]}

    class FakeControl:
        def inspect(self, timeout):
            assert timeout == 1
            return FakeInspector()

    class FakeResult:
        def get(self, *, timeout, disable_sync_subtasks):
            assert timeout == 3
            assert disable_sync_subtasks is False
            return {"rasterio": True, "geopandas": True}

    class FakeApp:
        control = FakeControl()

        def send_task(self, name, *, queue):
            assert name == "qcopilot.workflow.health"
            assert queue == "gis.default"
            return FakeResult()

    snapshot = WorkerCapabilityRegistry(FakeApp()).probe(
        force=True,
        capability_ids={"rasterio"},
    )
    assert snapshot.find("rasterio", scope_id="gis.default")[0].status == "available"


def test_worker_probe_allows_qgis_provider_warmup() -> None:
    class FakeInspector:
        def ping(self):
            return {"gis.qgis@localhost": {"ok": "pong"}}

        def active_queues(self):
            return {"gis.qgis@localhost": [{"name": "gis.qgis"}]}

    class FakeControl:
        def inspect(self, timeout):
            assert timeout == 1
            return FakeInspector()

    class FakeResult:
        def get(self, *, timeout, disable_sync_subtasks):
            assert timeout == 15
            assert disable_sync_subtasks is False
            return {"qgis": True, "native_buffer": True}

    class FakeApp:
        control = FakeControl()

        def send_task(self, name, *, queue):
            assert name == "qcopilot.workflow.qgis_health"
            assert queue == "gis.qgis"
            return FakeResult()

    snapshot = WorkerCapabilityRegistry(FakeApp()).probe(
        force=True,
        capability_ids={"qgis_native_buffer"},
    )
    assert snapshot.find("qgis_native_buffer", scope_id="gis.qgis")[0].status == "available"
