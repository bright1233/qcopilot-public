from __future__ import annotations

import asyncio
import hashlib
import json
import os
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:
    import geopandas as gpd
except ImportError:  # QGIS-only Worker does not need the default GIS stack.
    gpd = None  # type: ignore[assignment]

try:
    import rasterio
except ImportError:  # QGIS-only Worker does not need the raster stack.
    rasterio = None  # type: ignore[assignment]

from app.algorithm.catalog import algorithm_catalog
from app.core.config import Settings, get_settings
from app.platform.jobs.celery_app import celery_app
from app.workflow.artifacts import ArtifactStore
from app.workflow.compiler import ExecutableNode, Scheduler, WorkflowCompiler
from app.workflow.data_nodes import build_data_execution_result
from app.workflow.lease import WorkflowLeaseHeartbeat
from app.workflow.persistence import WorkflowPersistence
from app.workflow.raster_tools import RasterCatalog, RasterData, build_raster_handler
from app.workflow.registry import build_gis_tool_registry
from app.workflow.runtime import ExecutionContext, WorkflowCancelled
from app.workflow.schemas import (
    ArtifactRef,
    LayerDescriptor,
    ToolExecutionResult,
    WorkflowDefinition,
)
from app.workflow.validators import ValidationContext, WorkflowValidator
from app.workflow.vector_tools import GeoDataCatalog, build_vector_handler


class WorkerCatalog:
    def __init__(self) -> None:
        self.vector = GeoDataCatalog()
        self.raster = RasterCatalog()

    def get(self, key: str) -> Any:
        try:
            return self.vector.get(key)
        except Exception:
            return self.raster.get(key)

    def put(self, key: str, value: Any) -> None:
        if gpd is not None and isinstance(value, gpd.GeoDataFrame):
            self.vector.put(key, value)
        elif isinstance(value, RasterData):
            self.raster.put(key, value)
        else:
            raise TypeError(f"unsupported worker catalog value: {type(value).__name__}")


@celery_app.task(name="qcopilot.workflow.health")
def health_task() -> dict[str, Any]:
    settings = get_settings()
    return {
        "worker_name": socket.gethostname(),
        "queues": [settings.celery_default_queue],
        "geopandas": _module_available("geopandas"),
        "rasterio": _module_available("rasterio"),
        "gdal": _module_available("osgeo"),
        "pyqgis": _module_available("qgis"),
    }


@celery_app.task(
    bind=True,
    name="qcopilot.workflow.execute",
    acks_late=True,
    track_started=True,
)
def execute_workflow_task(
    task: Any,
    run_id: str,
    workflow_json: dict[str, Any],
    project_id: str,
    layers_json: list[dict[str, Any]],
    input_values: dict[str, Any],
    initial_statuses: dict[str, str] | None = None,
) -> dict[str, Any]:
    return asyncio.run(
        _execute_workflow(
            task,
            run_id,
            workflow_json,
            project_id,
            layers_json,
            input_values,
            initial_statuses or {},
        )
    )


async def _execute_workflow(
    task: Any,
    run_id: str,
    workflow_json: dict[str, Any],
    project_id: str,
    layers_json: list[dict[str, Any]],
    input_values: dict[str, Any],
    initial_statuses: dict[str, str],
) -> dict[str, Any]:
    settings = get_settings()
    repository = _repository(settings)
    workflow = WorkflowDefinition.model_validate(workflow_json)
    snapshot = repository.load_run_snapshot(run_id)
    if snapshot is not None and snapshot["run"]["status"] == "completed":
        return {"run_id": run_id, "status": "completed", "reused": True}
    if snapshot is not None and snapshot["run"]["cancel_requested"]:
        return {"run_id": run_id, "status": "cancelled", "skipped": True}
    store = _artifact_store(settings)
    catalog = _load_inputs(
        repository, store, project_id, layers_json, input_values, settings=settings
    )
    registry = build_gis_tool_registry()
    algorithm_catalog.sync_registry(registry)
    validator = WorkflowValidator(registry)
    context = ValidationContext(
        project_id=project_id,
        layers={item["id"]: LayerDescriptor.model_validate(item) for item in layers_json},
        permissions={"gis.vector.execute", "gis.raster.execute"},
        confirmation_passed=True,
    )
    compiler = WorkflowCompiler(registry, validator)
    compiled = compiler.compile(workflow, context)
    planning_audit_id = workflow.metadata.get("planning_audit_id")
    persisted_context = dict((snapshot or {}).get("run", {}).get("execution_context_json") or {})
    execution_context_snapshot = {
        **persisted_context,
        "executor": "celery",
        "worker_name": socket.gethostname(),
        "worker_task_id": task.request.id,
        "layers": layers_json,
    }
    if planning_audit_id:
        execution_context_snapshot["planning_audit_id"] = planning_audit_id
    repository.update_run(
        run_id,
        status="running",
        started_at=datetime.now(UTC),
        execution_context_json=execution_context_snapshot,
        worker_task_id=task.request.id,
        worker_name=socket.gethostname(),
        timeout_seconds=settings.workflow_run_timeout_seconds,
    )
    repository.record_event(run_id, "workflow.started", {"run_id": run_id}, task.request.id)
    for node_id in compiled.disabled_node_ids:
        repository.record_event(
            run_id,
            "workflow.node.skipped",
            {"node_id": node_id, "reason": "disabled"},
            task.request.id,
        )
    vector_handler = build_vector_handler(store)
    raster_handler = build_raster_handler(store)
    execution_context = ExecutionContext(
        run_id,
        project_id,
        task_id=task.request.id,
        artifact_store=store,
        data_catalog=catalog,
        workflow_id=workflow.workflow_id,
    )
    scheduler = Scheduler(compiled)
    persisted_statuses = {
        item["node_id"]: ("completed" if item["status"] == "completed" else "pending")
        for item in (snapshot["nodes"] if snapshot else [])
    }
    scheduler.statuses.update({**persisted_statuses, **initial_statuses})
    outputs: dict[str, ToolExecutionResult] = {}
    final_output_ports = {
        (item.source_node_id, item.source_port): item.name for item in workflow.outputs
    }
    if snapshot:
        for item in snapshot["nodes"]:
            if item["status"] == "completed" and item["output_json"]:
                output = ToolExecutionResult.model_validate(item["output_json"])
                outputs[item["node_id"]] = output
                # A data node emits a governed project-layer reference, not a
                # row in workflow_artifacts.  It is resolved again from the
                # run's layer bindings when a retry/resume starts.
                if str(item.get("tool_name") or "").startswith("data:"):
                    continue
                for ref in output.outputs.values():
                    _load_artifact_into_catalog(repository, store, catalog, project_id, ref.id)

    try:
        while not scheduler.completed():
            ready = scheduler.ready_nodes()
            if not ready:
                if scheduler.failed():
                    break
                raise RuntimeError("scheduler made no progress")
            for node in ready:
                _apply_run_controls(repository, run_id, execution_context)
                await execution_context.check_cancelled()
                await _run_node(
                    task,
                    repository,
                    store,
                    scheduler,
                    node,
                    outputs,
                    input_values,
                    execution_context,
                    vector_handler,
                    raster_handler,
                    final_output_ports,
                )
    except WorkflowCancelled as exc:
        repository.update_run(
            run_id,
            status="cancelled",
            error_message=str(exc),
            execution_context_json={
                **execution_context_snapshot,
                "local_state": {
                    **dict(execution_context_snapshot.get("local_state") or {}),
                    "gis": {
                        **dict(
                            (execution_context_snapshot.get("local_state") or {}).get("gis")
                            or {}
                        ),
                        "phase": "cancelled",
                    },
                },
            },
        )
        repository.record_event(run_id, "workflow.cancelled", {"reason": str(exc)}, task.request.id)
        return {"run_id": run_id, "status": "cancelled"}
    except Exception as exc:
        repository.update_run(
            run_id,
            status="failed",
            error_message=str(exc),
            execution_context_json={
                **execution_context_snapshot,
                "local_state": {
                    **dict(execution_context_snapshot.get("local_state") or {}),
                    "gis": {
                        **dict(
                            (execution_context_snapshot.get("local_state") or {}).get("gis")
                            or {}
                        ),
                        "phase": "failed",
                        "error": type(exc).__name__,
                    },
                },
            },
            completed_at=datetime.now(UTC),
        )
        repository.record_event(run_id, "workflow.failed", {"error": str(exc)}, task.request.id)
        raise

    final_outputs = _collect_outputs(compiled, outputs)
    serialized = {name: ref.model_dump() for name, ref in final_outputs.items()}
    status = "failed" if scheduler.failed() else "completed"
    repository.update_run(
        run_id,
        status=status,
        progress=100 if status == "completed" else 0,
        output_artifacts_json=serialized,
        execution_context_json={
            **execution_context_snapshot,
            "local_state": {
                **dict(execution_context_snapshot.get("local_state") or {}),
                "gis": {
                    **dict((execution_context_snapshot.get("local_state") or {}).get("gis") or {}),
                    "phase": status,
                    "completed_node_count": sum(
                        item == "completed" for item in scheduler.statuses.values()
                    ),
                    "failed_node_count": sum(
                        item == "failed" for item in scheduler.statuses.values()
                    ),
                },
            },
        },
        completed_at=datetime.now(UTC),
    )
    repository.record_event(
        run_id,
        "workflow.completed" if status == "completed" else "workflow.failed",
        {"run_id": run_id},
        task.request.id,
    )
    return {"run_id": run_id, "status": status, "artifacts": serialized}


async def _run_node(
    task: Any,
    repository: WorkflowPersistence,
    store: ArtifactStore,
    scheduler: Scheduler,
    node: ExecutableNode,
    outputs: dict[str, ToolExecutionResult],
    input_values: dict[str, Any],
    context: ExecutionContext,
    vector_handler: Any,
    raster_handler: Any,
    final_output_ports: dict[tuple[str, str], str],
) -> None:
    scheduler.mark(node.node.id, "running")
    worker_name = f"{socket.gethostname()}:{os.getpid()}"
    started_at = datetime.now(UTC)
    node_run_id = repository.save_node_run(
        context.run_id,
        node.node.id,
        node.node.tool_name,
        status="running",
        worker_task_id=task.request.id,
        worker_name=worker_name,
        attempt=1,
        started_at=started_at,
    )
    repository.record_event(
        context.run_id,
        "workflow.node.started",
        {"node_id": node.node.id, "worker_name": worker_name},
        task.request.id,
    )
    inputs = _resolve_inputs(node, outputs, input_values)
    handler = vector_handler if node.node.tool_name.startswith("vector.") else raster_handler
    max_attempts = node.node.retry_policy.max_attempts
    for attempt in range(1, max_attempts + 1):
        try:
            if attempt > 1:
                repository.save_node_run(
                    context.run_id,
                    node.node.id,
                    node.node.tool_name,
                    status="running",
                    attempt=attempt,
                    started_at=datetime.now(UTC),
                )
            await _cooperative_delay(
                context,
                float(node.node.params.get("execution_delay_seconds", 0)),
                repository,
                context.run_id,
            )
            # Stage 6.5 uses this bounded parameter as a real worker-side
            # transient fixture; it is not a fallback or a mock handler.
            transient_failures = int(node.node.params.get("execution_transient_failures", 0))
            if attempt <= transient_failures:
                raise RuntimeError("transient fixture failure")
            with WorkflowLeaseHeartbeat(
                repository,
                context.run_id,
                node_id=node.node.id,
                worker_task_id=task.request.id,
                worker_name=worker_name,
            ):
                if node.node.node_type == "data":
                    result = build_data_execution_result(node.node)
                else:
                    result = handler.run(node, inputs, dict(node.node.params), context)
            outputs[node.node.id] = result
            scheduler.mark(node.node.id, "completed" if result.success else "failed")
            refs = list(result.outputs.values())
            for port_name, ref in result.outputs.items():
                _save_artifact(
                    repository,
                    store,
                    ref,
                    context,
                    node_run_id,
                    node,
                    port_name=port_name,
                    final_output_name=final_output_ports.get((node.node.id, port_name)),
                )
                repository.record_event(
                    context.run_id,
                    "workflow.artifact.created",
                    {"node_id": node.node.id, "artifact_id": ref.id},
                    task.request.id,
                )
            repository.save_node_run(
                context.run_id,
                node.node.id,
                node.node.tool_name,
                status=scheduler.statuses[node.node.id],
                attempt=attempt,
                output_json=result.model_dump(),
                artifact_ids=[ref.id for ref in refs],
                completed_at=datetime.now(UTC),
                duration_ms=int((datetime.now(UTC) - started_at).total_seconds() * 1000),
            )
            repository.record_event(
                context.run_id,
                "workflow.node.completed",
                {"node_id": node.node.id, "metrics": result.metrics, "attempt": attempt},
                task.request.id,
            )
            return
        except WorkflowCancelled as exc:
            scheduler.mark(node.node.id, "cancelled")
            repository.save_node_run(
                context.run_id,
                node.node.id,
                node.node.tool_name,
                status="cancelled",
                attempt=attempt,
                error_message=str(exc),
                completed_at=datetime.now(UTC),
            )
            repository.record_event(
                context.run_id,
                "workflow.node.cancelled",
                {"node_id": node.node.id, "attempt": attempt, "reason": str(exc)},
                task.request.id,
            )
            raise
        except Exception as exc:
            retryable = any(
                token.lower() in f"{type(exc).__name__} {exc}".lower()
                for token in node.node.retry_policy.retryable_errors
            )
            if retryable and attempt < max_attempts:
                delay = (
                    node.node.retry_policy.backoff_seconds[attempt - 1]
                    if attempt - 1 < len(node.node.retry_policy.backoff_seconds)
                    else 0
                )
                repository.save_node_run(
                    context.run_id,
                    node.node.id,
                    node.node.tool_name,
                    status="retrying",
                    attempt=attempt,
                    error_message=str(exc),
                )
                repository.record_event(
                    context.run_id,
                    "workflow.node.retry",
                    {"node_id": node.node.id, "attempt": attempt, "delay": delay},
                    task.request.id,
                )
                if delay:
                    await asyncio.sleep(delay)
                continue
            scheduler.mark(node.node.id, "failed")
            repository.save_node_run(
                context.run_id,
                node.node.id,
                node.node.tool_name,
                status="failed",
                attempt=attempt,
                error_message=str(exc),
                completed_at=datetime.now(UTC),
            )
            repository.record_event(
                context.run_id,
                "workflow.node.failed",
                {"node_id": node.node.id, "error": str(exc), "attempt": attempt},
                task.request.id,
            )
            raise


async def _cooperative_delay(
    context: ExecutionContext,
    seconds: float,
    repository: WorkflowPersistence,
    run_id: str,
) -> None:
    if seconds <= 0:
        return
    if seconds > 300:
        raise ValueError("execution_delay_seconds exceeds the 300 second safety limit")
    deadline = asyncio.get_running_loop().time() + seconds
    while True:
        repository.heartbeat_run(run_id)
        snapshot = repository.load_run_snapshot(run_id)
        if snapshot and snapshot["run"]["cancel_requested"]:
            context.request_cancel()
        await context.check_cancelled()
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            return
        await asyncio.sleep(min(0.1, remaining))


def _apply_run_controls(
    repository: WorkflowPersistence, run_id: str, context: ExecutionContext
) -> None:
    snapshot = repository.load_run_snapshot(run_id)
    if snapshot and snapshot["run"]["cancel_requested"]:
        context.request_cancel()


def _resolve_inputs(
    node: ExecutableNode,
    outputs: dict[str, ToolExecutionResult],
    input_values: dict[str, Any],
) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for binding in node.bindings:
        if binding.source_node_id:
            upstream = outputs.get(binding.source_node_id)
            values[binding.input_name] = (
                upstream.outputs.get(binding.source_port or "") if upstream else None
            )
        elif binding.layer_id:
            values[binding.input_name] = _catalog_key(
                input_values.get(binding.layer_id, binding.layer_id)
            )
        elif binding.artifact_id:
            values[binding.input_name] = _catalog_key(
                input_values.get(binding.artifact_id, binding.artifact_id)
            )
        else:
            values[binding.input_name] = binding.value
    return values


def _catalog_key(value: Any) -> Any:
    if isinstance(value, dict) and isinstance(value.get("id"), str):
        return value["id"]
    return value


def _collect_outputs(
    compiled: Any, outputs: dict[str, ToolExecutionResult]
) -> dict[str, ArtifactRef]:
    result: dict[str, ArtifactRef] = {}
    for output in compiled.outputs:
        node_result = outputs.get(output["source_node_id"])
        if node_result and output["source_port"] in node_result.outputs:
            result[output["name"]] = node_result.outputs[output["source_port"]]
    return result


def _load_inputs(
    repository: WorkflowPersistence,
    store: ArtifactStore,
    project_id: str,
    layers_json: list[dict[str, Any]],
    input_values: dict[str, Any],
    *,
    settings: Settings | None = None,
) -> WorkerCatalog:
    catalog = WorkerCatalog()
    project_resolver = None
    for item in layers_json:
        descriptor = LayerDescriptor.model_validate(item)
        # ``artifact`` is the governed storage kind used by workflow result
        # layers.  Data nodes may consume a previous intermediate/final
        # result just like a PostGIS or GeoTIFF project layer, so it must be
        # materialized in the worker catalog as well.
        if descriptor.metadata.get("storage_kind") not in {"postgis", "asset", "artifact"}:
            continue
        if project_resolver is None:
            from app.workflow.project_inputs import ProjectLayerInputResolver

            runtime_settings = settings or get_settings()
            project_resolver = ProjectLayerInputResolver(
                stage4_database_url=runtime_settings.stage4_database_url,
                asset_root=runtime_settings.data_asset_root,
                settings=runtime_settings,
            )
        value = project_resolver.load(descriptor, project_id)
        catalog.put(descriptor.id, value)
    for key, value in input_values.items():
        artifact_id = value.get("id") if isinstance(value, dict) else value
        if not isinstance(artifact_id, str):
            continue
        artifact = repository.get_artifact(artifact_id, project_id=project_id)
        if artifact is None:
            continue
        _load_artifact_into_catalog(repository, store, catalog, project_id, artifact_id, key)
    return catalog


def _load_artifact_into_catalog(
    repository: WorkflowPersistence,
    store: ArtifactStore,
    catalog: WorkerCatalog,
    project_id: str,
    artifact_id: str,
    alias: str | None = None,
) -> None:
    artifact = repository.get_artifact(artifact_id, project_id=project_id)
    if artifact is None:
        raise RuntimeError(f"managed artifact is unavailable: {artifact_id}")
    path = store.path_for_external(artifact_id)
    if artifact["artifact_type"] == "vector":
        if gpd is None:
            raise RuntimeError("GeoPandas is unavailable in the GIS Worker runtime")
        value = gpd.read_file(path)
    elif artifact["artifact_type"] == "raster":
        if rasterio is None:
            raise RuntimeError("Rasterio is unavailable in the GIS Worker runtime")
        with rasterio.open(path) as dataset:
            value = RasterData(dataset.read(), dataset.profile.copy())
    else:
        return
    catalog.put(artifact_id, value)
    if alias:
        catalog.put(alias, value)


def _save_artifact(
    repository: WorkflowPersistence,
    store: ArtifactStore,
    ref: ArtifactRef,
    context: ExecutionContext,
    node_run_id: str,
    node: ExecutableNode,
    *,
    port_name: str = "output",
    final_output_name: str | None = None,
) -> None:
    # Data nodes only reference an existing governed project layer; they do
    # not create a new artifact or a duplicate layer row.
    if node.node.node_type == "data":
        return
    stored = store.get(ref.id, project_id=context.project_id)
    # Published spatial outputs must outlive the worker task.  Otherwise the
    # layer catalog can contain a valid row that points at an artifact which
    # the TTL cleanup removes immediately after the run.
    if ref.artifact_type in {"vector", "raster"}:
        stored.temporary = False
        stored.expires_at = None
    layer_id = f"workflow_layer_{ref.id[-24:]}"
    ref.layer_id = layer_id
    ref.metadata["provenance"] = {
        **stored.provenance,
        "workflow_id": context.workflow_id,
        "workflow_run_id": context.run_id,
        "node_id": node.node.id,
        "tool_name": node.node.tool_name,
        "tool_version": node.node.tool_version,
        "params_hash": hashlib.sha256(
            json.dumps(node.node.params, sort_keys=True).encode()
        ).hexdigest(),
        "created_at": stored.created_at.isoformat(),
    }
    repository.save_artifact(
        {
            "id": ref.id,
            "project_id": stored.project_id,
            "workflow_run_id": stored.workflow_run_id,
            "node_run_id": node_run_id,
            "artifact_type": ref.artifact_type,
            "format": ref.format,
            "storage_uri": ref.storage_uri,
            "layer_id": layer_id,
            "crs": ref.crs,
            "geometry_type": ref.geometry_type,
            "bbox_json": ref.bbox,
            "size_bytes": ref.metadata.get("size_bytes"),
            "checksum": ref.metadata.get("checksum"),
            "metadata_json": ref.metadata,
            "temporary": stored.temporary,
            "created_at": stored.created_at,
            "expires_at": stored.expires_at,
        }
    )
    if ref.artifact_type in {"vector", "raster"}:
        config = dict((node.node.metadata or {}).get("output_layers") or {}).get(port_name) or {}
        enabled = config.get("enabled", True)
        if enabled:
            output_level = str(
                config.get("level") or ("final" if final_output_name else "intermediate")
            )
            display_name = str(
                config.get("name")
                or final_output_name
                or node.node.output_aliases.get(port_name)
                or f"{context.workflow_id}-{node.node.label or node.node.id}"
            )
            visible = bool(config.get("visible", output_level == "final"))
            metadata = {
                **ref.metadata,
                "is_ai": True,
                "source": "workflow",
                "category": "工作流结果",
                "workflow_id": context.workflow_id,
                "workflow_run_id": context.run_id,
                "node_id": node.node.id,
                "node_run_id": node_run_id,
                "artifact_id": ref.id,
                "layer_name": display_name,
                "output_level": output_level,
                "is_final": output_level == "final",
                "source_crs": ref.crs,
                "geometry_type": ref.geometry_type,
                "feature_count": ref.metadata.get("feature_count"),
            }
            # Keep the configured display name/output level in the immutable
            # artifact inventory as well as the project layer catalog.  Run
            # reloads reconstruct their layer descriptors from this record.
            repository.save_artifact(
                {
                    "id": ref.id,
                    "metadata_json": metadata,
                    "layer_id": layer_id,
                    "temporary": False,
                    "expires_at": None,
                }
            )
            repository.publish_workflow_layer(
                project_id=context.project_id,
                layer_id=layer_id,
                name=display_name,
                layer_type=ref.artifact_type,
                visible=visible,
                metadata=metadata,
            )


def _repository(settings: Settings | None = None) -> WorkflowPersistence:
    runtime_settings = settings or get_settings()
    if runtime_settings.workflow_persistence.lower() != "postgres":
        raise RuntimeError("Celery workflow worker requires PostgreSQL persistence")
    repository = WorkflowPersistence(runtime_settings.database_url, settings=runtime_settings)
    repository.check_connection()
    return repository


def _artifact_store(settings: Settings | None = None) -> ArtifactStore:
    runtime_settings = settings or get_settings()
    root = (
        Path(runtime_settings.workflow_artifact_root)
        if runtime_settings.workflow_artifact_root
        else None
    )
    return ArtifactStore(root)


def _module_available(name: str) -> bool:
    try:
        __import__(name)
    except ImportError:
        return False
    return True
