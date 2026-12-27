"""Workflow dependency diagnostics and execution route helpers."""

from __future__ import annotations

from typing import Any

from app.runtime.readiness import RuntimeReadinessService
from app.workflow.worker import CeleryWorkflowExecutor, WorkerConfig


class WorkflowDiagnosticsMixin:
    def startup(self) -> None:
        """Validate configured production dependencies without fallback."""

        if self.persistence:
            self.persistence.check_connection()
        if self.settings.workflow_executor.lower() == "celery":
            self._celery_executor().check_broker()

    def _celery_executor(self) -> CeleryWorkflowExecutor:
        return CeleryWorkflowExecutor(
            WorkerConfig(
                broker_url=self.settings.celery_broker_url,
                default_queue=self.settings.celery_default_queue,
                qgis_queue=self.settings.celery_qgis_queue,
            ),
            outbox_enabled=self.settings.outbox_enabled,
            outbox_session_factory=self.persistence.session_factory
            if self.persistence is not None
            else None,
        )

    def diagnostics(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "workflow_repository": "postgres" if self.persistence else "memory",
            "workflow_executor": self.settings.workflow_executor.lower(),
            "database_connected": False,
            "database_schema_ready": not bool(self.persistence),
            "database_schema_missing": [],
            "rabbitmq_connected": False,
            "celery_worker_ready": False,
            "worker_names": [],
            "worker_queues": {},
            "report_worker_ready": False,
            "storage_ready": self.artifact_store.root.exists(),
            "gdal_capability": self._module_available("osgeo"),
            "qgis_capability": self._module_available("qgis"),
            "docx_renderer": self._module_available("docx"),
            "pdf_backend": self.settings.pdf_backend.lower(),
            "pdf_converter": False,
            "mcp_gateway_ready": False,
            "mcp_required_servers_ready": True,
            "mcp_servers": [],
        }
        if self.persistence:
            try:
                self.persistence.check_connection()
                result["database_connected"] = True
                from sqlalchemy import inspect as sqlalchemy_inspect

                inspector = sqlalchemy_inspect(self.persistence.engine)
                if inspector.has_table("knowledge_bases"):
                    required_columns = {"maintainer_id"}
                    actual_columns = {
                        item["name"] for item in inspector.get_columns("knowledge_bases")
                    }
                    missing = sorted(required_columns - actual_columns)
                    result["database_schema_missing"] = missing
                    result["database_schema_ready"] = not missing
                else:
                    result["database_schema_missing"] = ["knowledge_bases"]
                    result["database_schema_ready"] = False
            except Exception:
                result["database_connected"] = False
                result["database_schema_ready"] = False
                result["database_schema_missing"] = ["schema_probe_failed"]
        if self.settings.mcp_enabled and (
            not self.persistence
            or (result["database_connected"] and result["database_schema_ready"])
        ):
            try:
                from sqlalchemy import select

                from app.db.models import MCPServer
                from app.mcp.registry import _session_factory

                with _session_factory()() as db:
                    servers = list(db.scalars(select(MCPServer).order_by(MCPServer.server_key)))
                result["mcp_gateway_ready"] = True
                result["mcp_servers"] = [
                    {
                        "server_key": item.server_key,
                        "status": item.status,
                        "enabled": item.enabled,
                        "required_for_readiness": item.required_for_readiness,
                    }
                    for item in servers
                ]
                required = [item for item in servers if item.required_for_readiness]
                result["mcp_required_servers_ready"] = all(
                    item.enabled and item.status == "healthy" for item in required
                )
            except Exception:
                result["mcp_gateway_ready"] = False
                result["mcp_required_servers_ready"] = False
        elif self.settings.mcp_enabled:
            result["mcp_gateway_ready"] = False
            result["mcp_required_servers_ready"] = False
        if self.settings.pdf_backend.lower() == "libreoffice":
            try:
                from app.reporting.pdf_service import LibreOfficeHeadlessAdapter

                result["pdf_converter"] = bool(LibreOfficeHeadlessAdapter().executable)
            except Exception:
                result["pdf_converter"] = False
        if self.settings.workflow_executor.lower() == "celery":
            try:
                executor = self._celery_executor()
                executor.check_broker()
                result["rabbitmq_connected"] = True
                inspect = executor._app().control.inspect(timeout=1)
                workers = inspect.ping() or {}
                result["worker_names"] = sorted(workers)
                result["celery_worker_ready"] = bool(workers)
                active_queues = inspect.active_queues() or {}
                result["worker_queues"] = {
                    name: sorted(queue.get("name", "") for queue in queues if queue.get("name"))
                    for name, queues in active_queues.items()
                }
                result["report_worker_ready"] = any(
                    self.settings.celery_report_queue in queues
                    for queues in result["worker_queues"].values()
                )
            except Exception:
                pass
        # Stage 9.5 governance: retain the legacy scalar fields above for
        # clients, but derive scoped Capability and Runtime Readiness facts
        # from trusted probes rather than from imports or queue config alone.
        celery_runtime = None
        if self.settings.workflow_executor.lower() == "celery":
            try:
                celery_runtime = self._celery_executor()._app()
            except Exception:
                celery_runtime = None
        capability_registry = self.capability_registry
        if celery_runtime is not None and capability_registry.celery_app is None:
            capability_registry.celery_app = celery_runtime
        capability_snapshot = capability_registry.probe(force=True)
        capability_registry.add_service_capability(
            capability_snapshot,
            "postgresql",
            scope_id="backend",
            status="available"
            if result["database_connected"] and result["database_schema_ready"]
            else "unavailable",
            details={
                "repository": result["workflow_repository"],
                "schema_missing": result["database_schema_missing"],
            },
            required_for_platform=True,
        )
        postgis_version = self._postgis_version() if result["database_connected"] else None
        capability_registry.add_service_capability(
            capability_snapshot,
            "postgis",
            scope_id="backend",
            status="available" if postgis_version else "unavailable",
            version=postgis_version,
            details={"sql_probe": "PostGIS_Full_Version"},
        )
        capability_registry.add_service_capability(
            capability_snapshot,
            "rabbitmq",
            scope_id="backend",
            status="available" if result["rabbitmq_connected"] else "unavailable",
            required_for_platform=True,
        )
        capability_registry.add_service_capability(
            capability_snapshot,
            "celery",
            scope_id="backend",
            status="available" if result["celery_worker_ready"] else "unavailable",
            details={"workers": result["worker_names"]},
            required_for_platform=True,
        )
        capability_registry.add_service_capability(
            capability_snapshot,
            "mcp_http",
            scope_id="mcp.gateway",
            status=(
                "available"
                if result["mcp_gateway_ready"] and result["mcp_required_servers_ready"]
                else "unavailable"
            ),
            details={"servers": result["mcp_servers"]},
        )
        readiness = RuntimeReadinessService(capability_snapshot)
        database_ready = result["database_connected"] and result["database_schema_ready"]
        runtimes = readiness.evaluate(
            database_connected=database_ready,
            rabbitmq_connected=result["rabbitmq_connected"],
            storage_ready=result["storage_ready"],
            mcp_gateway_ready=result["mcp_gateway_ready"],
            mcp_required_servers_ready=result["mcp_required_servers_ready"],
        )
        platform_status, platform_reason = readiness.platform_status(
            database_connected=database_ready,
            rabbitmq_connected=result["rabbitmq_connected"],
            storage_ready=result["storage_ready"],
            mcp_required_servers_ready=result["mcp_required_servers_ready"],
        )
        result.update(
            {
                "readiness_contract_version": "stage9.5.v1",
                "platform": {"status": platform_status, "reason": platform_reason},
                "runtimes": {key: value.model_dump(mode="json") for key, value in runtimes.items()},
                "runtime_availability": {key: value.status for key, value in runtimes.items()},
                "workers": [item.model_dump(mode="json") for item in capability_snapshot.workers],
                "capabilities": [
                    item.model_dump(mode="json") for item in capability_snapshot.capabilities
                ],
                "capability_snapshot_checked_at": capability_snapshot.checked_at.isoformat(),
                "capability_drift_events": [
                    item.model_dump(mode="json") for item in capability_snapshot.drift_events
                ],
            }
        )
        result["gdal_capability_scope"] = {
            "base_process": next(
                (
                    item.model_dump(mode="json")
                    for item in capability_snapshot.capabilities
                    if item.capability_id == "gdal" and item.scope_id == "fastapi"
                ),
                None,
            ),
            "gis_default_worker": next(
                (
                    item.model_dump(mode="json")
                    for item in capability_snapshot.capabilities
                    if item.capability_id == "gdal" and item.scope_id == "gis.default"
                ),
                None,
            ),
        }
        result["qgis_capability_scope"] = {
            "base_process": next(
                (
                    item.model_dump(mode="json")
                    for item in capability_snapshot.capabilities
                    if item.capability_id == "pyqgis" and item.scope_id == "fastapi"
                ),
                None,
            ),
            "gis_qgis_worker": next(
                (
                    item.model_dump(mode="json")
                    for item in capability_snapshot.capabilities
                    if item.capability_id == "pyqgis" and item.scope_id == "gis.qgis"
                ),
                None,
            ),
        }
        return result

    def _postgis_version(self) -> str | None:
        if self.persistence is None:
            return None
        try:
            from sqlalchemy import text

            with self.persistence.session_factory() as session:
                value = session.execute(text("SELECT PostGIS_Full_Version()")).scalar()
            return str(value) if value else None
        except Exception:
            return None

    @staticmethod
    def _module_available(name: str) -> bool:
        try:
            __import__(name)
        except ImportError:
            return False
        return True
