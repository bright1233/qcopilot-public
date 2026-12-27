"""Workflow generation, validation and execution lifecycle operations."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from app.agent.local_state import LocalStateManager
from app.workflow.generator import (
    WorkflowDraft,
)
from app.workflow.project_inputs import ProjectLayerInputResolver, workflow_layer_ids
from app.workflow.runtime import ExecutionContext, LocalWorkflowExecutor
from app.workflow.schemas import (
    LayerDescriptor,
    ValidationIssue,
    ValidationResult,
    WorkflowDefinition,
)
from app.workflow.state import WorkflowRunState
from app.workflow.subworkflow import SubworkflowResolutionError
from app.workflow.validators import ValidationContext
from app.workflow.worker import WorkerUnavailable


class WorkflowExecutionMixin:
    @staticmethod
    def _execution_context(
        definition: WorkflowDefinition,
        *,
        executor: str,
        **values: Any,
    ) -> dict[str, Any]:
        """Build a persisted context while retaining planning provenance."""

        context: dict[str, Any] = {"executor": executor}
        planning_audit_id = definition.metadata.get("planning_audit_id")
        if isinstance(planning_audit_id, str) and planning_audit_id:
            context["planning_audit_id"] = planning_audit_id
        context.update(values)
        return context

    @staticmethod
    def _set_gis_local_state(
        run: WorkflowRunState, phase: str, **values: Any
    ) -> dict[str, dict[str, Any]]:
        """Update bounded GIS subgraph state and return its persistence form."""

        holder = {"agent_local": dict(run.local_state)}
        current = LocalStateManager.read(holder, "gis")
        LocalStateManager.commit(
            holder,
            "gis",
            {"phase": phase, **values},
            expected_version=int(current.get("version", 0) or 0),
        )
        run.local_state = holder["agent_local"]
        return run.local_state

    @staticmethod
    def _plan_hash(definition: WorkflowDefinition) -> str:
        payload = json.dumps(
            definition.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def generate(
        self,
        goal: str,
        *,
        project_id: str,
        selected_layers: list[LayerDescriptor] | None = None,
        user_id: str = "system",
    ) -> WorkflowDraft:
        draft = self.generator.generate(
            goal,
            project_id=project_id,
            selected_layers=selected_layers,
            user_id=user_id,
        )
        if not draft.validation.valid:
            context = ValidationContext(
                project_id=project_id,
                user_id=user_id,
                layers={item.id: item for item in selected_layers or []},
            )
            draft = self.repair.repair(draft.definition, draft.validation, context)
        return draft

    def validate(
        self,
        definition: WorkflowDefinition,
        *,
        layers: list[LayerDescriptor] | None = None,
        permissions: set[str] | None = None,
        confirmed: bool = False,
    ):
        # Refresh release gates so a disabled catalog version cannot remain
        # executable in a long-lived API process.
        from app.algorithm.catalog import algorithm_catalog

        algorithm_catalog.sync_registry(self.registry)
        try:
            effective_definition = self.validator.expand(definition)
        except SubworkflowResolutionError as exc:
            return ValidationResult(
                valid=False,
                issues=[
                    ValidationIssue(
                        code=exc.code,
                        message=str(exc),
                        details={"workflow_id": exc.workflow_id} if exc.workflow_id else {},
                    )
                ],
                ordered_node_ids=[],
                requires_confirmation=False,
            )
        resolved_layers = self._resolve_execution_layers(
            effective_definition, definition.project_id, list(layers or [])
        )
        context = ValidationContext(
            project_id=definition.project_id,
            layers={item.id: item for item in resolved_layers},
            permissions=(
                permissions
                if permissions is not None
                else {"gis.vector.execute", "gis.raster.execute"}
            ),
            confirmation_passed=confirmed,
        )
        return self.validator.validate(effective_definition, context)

    def _resolve_execution_layers(
        self,
        definition: WorkflowDefinition,
        project_id: str,
        supplied: list[LayerDescriptor],
    ) -> list[LayerDescriptor]:
        for item in supplied:
            if item.project_id != project_id:
                raise ValueError(f"workflow layer belongs to another project: {item.id}")
        referenced_ids = workflow_layer_ids(definition)
        if not referenced_ids:
            return supplied
        # Development/unit workflows may intentionally use an in-memory
        # GeoDataCatalog.  Production is the only profile that must resolve
        # physical project inputs from PostgreSQL governance records.
        if not self.settings.is_production_runtime:
            return supplied
        resolver = ProjectLayerInputResolver(settings=self.settings)
        governed = resolver.resolve_descriptors(project_id, referenced_ids)
        governed_ids = {item.id for item in governed}
        # Keep explicitly supplied non-layer descriptors (for example a prior
        # workflow artifact) but never let them replace a governed project
        # layer descriptor with client-controlled storage metadata.
        return governed + [item for item in supplied if item.id not in governed_ids]

    async def execute(
        self,
        definition: WorkflowDefinition,
        *,
        project_id: str,
        layers: list[LayerDescriptor] | None = None,
        input_values: dict[str, Any] | None = None,
        permissions: set[str] | None = None,
        confirmed: bool = False,
        task_id: str | None = None,
    ) -> WorkflowRunState:
        from app.algorithm.catalog import algorithm_catalog

        algorithm_catalog.sync_registry(self.registry)
        if definition.project_id != project_id:
            raise ValueError(
                "workflow project context mismatch: "
                f"definition={definition.project_id}, requested={project_id}"
            )
        # Composite workflow nodes are an authoring concern.  Persist and
        # execute the flattened DAG so every worker sees ordinary GIS tools.
        definition = self.validator.expand(definition)
        resolved_layers = self._resolve_execution_layers(definition, project_id, list(layers or []))
        context = ValidationContext(
            project_id=project_id,
            layers={item.id: item for item in resolved_layers},
            permissions=(
                permissions
                if permissions is not None
                else {"gis.vector.execute", "gis.raster.execute"}
            ),
            confirmation_passed=confirmed,
        )
        validation = self.validator.validate(definition, context)
        run = WorkflowRunState(
            id=f"workflow_run_{uuid4().hex[:16]}",
            definition=definition,
            project_id=project_id,
            confirmation_passed=confirmed,
            started_at=datetime.now(UTC),
        )
        self._set_gis_local_state(
            run,
            "validate",
            workflow_id=definition.workflow_id,
            definition_version=definition.version,
            plan_hash=self._plan_hash(definition),
            replan_count=0,
            recovery_count=0,
            node_count=len(definition.nodes),
        )
        self.runs[run.id] = run
        # Execution operates on a frozen definition snapshot.  Persisting it
        # here would turn a confirmed draft into a new catalog version and,
        # worse, could downgrade a published workflow to draft.  Saving or
        # publishing remains an explicit authoring operation.
        if self.persistence:
            self.persistence.create_run(
                run.id,
                definition,
                project_id=project_id,
                task_id=task_id,
                input_bindings=input_values or {},
                execution_context=self._execution_context(
                    definition,
                    executor=self.settings.workflow_executor.lower(),
                    layers=[item.model_dump() for item in resolved_layers],
                    local_state=run.local_state,
                ),
            )
            self.persistence.update_run(run.id, started_at=run.started_at)
        if not validation.valid:
            run.status = "failed"
            self._set_gis_local_state(run, "failed", error="validation")
            run.error = "; ".join(issue.message for issue in validation.errors)
            run.completed_at = datetime.now(UTC)
            run.duration_ms = (
                int((run.completed_at - run.started_at).total_seconds() * 1000)
                if run.started_at
                else None
            )
            if self.persistence:
                self.persistence.update_run(
                    run.id,
                    status=run.status,
                    error_message=run.error,
                    execution_context_json=self._execution_context(
                        definition,
                        executor=self.settings.workflow_executor.lower(),
                        layers=[item.model_dump() for item in resolved_layers],
                        local_state=run.local_state,
                    ),
                    completed_at=run.completed_at,
                    duration_ms=run.duration_ms,
                )
            return run
        if validation.requires_confirmation and not confirmed:
            run.status = "waiting_user"
            self._set_gis_local_state(run, "waiting_user", confirmation_required=True)
            run.events.append({"event_type": "workflow.waiting_user", "data": {"run_id": run.id}})
            if self.persistence:
                self.persistence.update_run(
                    run.id,
                    status=run.status,
                    execution_context_json=self._execution_context(
                        definition,
                        executor=self.settings.workflow_executor.lower(),
                        layers=[item.model_dump() for item in resolved_layers],
                        local_state=run.local_state,
                    ),
                )
                self.persistence.record_event(
                    run.id, "workflow.waiting_user", {"run_id": run.id}, task_id
                )
            return run
        compiled = self.compiler.compile(definition, context)
        if self.settings.workflow_executor.lower() == "celery":
            try:
                worker_task_id = self._celery_executor().enqueue_workflow(
                    workflow_run_id=run.id,
                    workflow=definition.model_dump(),
                    project_id=project_id,
                    layers=[item.model_dump() for item in resolved_layers],
                    input_values=input_values or {},
                    initial_statuses={},
                )
            except WorkerUnavailable as exc:
                run.status = "failed"
                self._set_gis_local_state(run, "failed", error="worker_unavailable")
                run.error = str(exc)
                run.completed_at = datetime.now(UTC)
                run.duration_ms = (
                    int((run.completed_at - run.started_at).total_seconds() * 1000)
                    if run.started_at
                    else None
                )
                if self.persistence:
                    self.persistence.update_run(
                        run.id,
                        status=run.status,
                        error_message=run.error,
                        execution_context_json=self._execution_context(
                            definition,
                            executor="celery",
                            local_state=run.local_state,
                        ),
                        completed_at=run.completed_at,
                        duration_ms=run.duration_ms,
                    )
                raise
            run.status = "queued"
            self._set_gis_local_state(run, "execute_dag", executor="celery")
            run.executor = "celery"
            run.worker_task_id = worker_task_id
            run.events.append(
                {
                    "event_type": "workflow.queued",
                    "data": {"run_id": run.id, "worker_task_id": worker_task_id},
                }
            )
            if self.persistence:
                self.persistence.update_run(
                    run.id,
                    status=run.status,
                    execution_context_json=self._execution_context(
                        definition,
                        executor="celery",
                        worker_task_id=worker_task_id,
                        layers=[item.model_dump() for item in resolved_layers],
                        local_state=run.local_state,
                    ),
                )
                self.persistence.record_event(
                    run.id,
                    "workflow.queued",
                    {"run_id": run.id, "worker_task_id": worker_task_id},
                    task_id,
                )
                for node in compiled.nodes:
                    self.persistence.save_node_run(
                        run.id,
                        node.node.id,
                        node.node.tool_name,
                        status="queued",
                        worker_task_id=worker_task_id,
                        attempt=1,
                    )
                for node in definition.nodes:
                    if node.id in compiled.disabled_node_ids:
                        self.persistence.save_node_run(
                            run.id,
                            node.id,
                            node.tool_name,
                            status="skipped",
                            worker_task_id=worker_task_id,
                            completed_at=datetime.now(UTC),
                        )
            return run
        executor = LocalWorkflowExecutor(self.dispatcher)
        execution_context = ExecutionContext(
            run.id,
            project_id,
            task_id=task_id,
            artifact_store=self.artifact_store,
            data_catalog=self.vector_data,
            workflow_id=definition.workflow_id,
        )
        run.status = "running"
        run.executor = "local"
        self._set_gis_local_state(run, "execute_dag", executor="local")
        if self.persistence:
            self.persistence.update_run(
                run.id,
                status=run.status,
                started_at=datetime.now(UTC),
                execution_context_json=self._execution_context(
                    definition, executor="local", local_state=run.local_state
                ),
            )
        result = await executor.execute(compiled, execution_context, input_values)
        run.status = result.status
        self._set_gis_local_state(
            run,
            "completed" if result.status == "completed" else "failed",
            completed_node_count=sum(
                status == "completed" for status in result.node_statuses.values()
            ),
            failed_node_count=sum(
                status == "failed" for status in result.node_statuses.values()
            ),
        )
        run.completed_at = datetime.now(UTC)
        run.duration_ms = (
            int((run.completed_at - run.started_at).total_seconds() * 1000)
            if run.started_at
            else None
        )
        run.node_statuses = result.node_statuses
        run.events = [{"event_type": item.event_type, "data": item.data} for item in result.events]
        run.artifacts = {name: ref.model_dump() for name, ref in result.outputs.items()}
        final_output_ports = {
            (item.source_node_id, item.source_port): item.name for item in definition.outputs
        }
        published_artifact_metadata: dict[str, dict[str, Any]] = {}
        for executable in compiled.nodes:
            node_result = result.node_outputs.get(executable.node.id)
            if not node_result:
                continue
            for port_name, ref in node_result.outputs.items():
                if (
                    ref.artifact_type not in {"vector", "raster"}
                    or ref.id not in self.artifact_store.records
                ):
                    continue
                artifact = self.artifact_store.get(ref.id, project_id=project_id)
                artifact.temporary = False
                artifact.expires_at = None
                config = (
                    dict((executable.node.metadata or {}).get("output_layers") or {}).get(port_name)
                    or {}
                )
                if config.get("enabled", True) is False:
                    continue
                output_name = final_output_ports.get((executable.node.id, port_name))
                level = str(config.get("level") or ("final" if output_name else "intermediate"))
                display_name = str(
                    config.get("name")
                    or output_name
                    or executable.node.output_aliases.get(port_name)
                    or f"{definition.name}-{executable.node.label or executable.node.id}"
                )
                published_metadata = {
                    "category": "工作流结果",
                    "layer_name": display_name,
                    "output_level": level,
                    "is_final": level == "final",
                    "visible": bool(config.get("visible", level == "final")),
                }
                published_artifact_metadata[ref.id] = published_metadata
                layer = self.publisher.publish(
                    artifact,
                    name=display_name,
                    layer_type=ref.artifact_type,
                    geometry_type=ref.geometry_type,
                    crs=ref.crs,
                    bbox=ref.bbox,
                    metadata=published_metadata,
                )
                run.layers.append(layer)
                if self.persistence:
                    self.persistence.publish_workflow_layer(
                        project_id=project_id,
                        layer_id=layer.id,
                        name=display_name,
                        layer_type=ref.artifact_type,
                        visible=bool(config.get("visible", level == "final")),
                        metadata={
                            **ref.metadata,
                            "is_ai": True,
                            "source": "workflow",
                            "category": "工作流结果",
                            "workflow_id": definition.workflow_id,
                            "workflow_run_id": run.id,
                            "node_id": executable.node.id,
                            "artifact_id": ref.id,
                            "layer_name": display_name,
                            "output_level": level,
                            "is_final": level == "final",
                            "source_crs": ref.crs,
                            "geometry_type": ref.geometry_type,
                            "feature_count": ref.metadata.get("feature_count"),
                        },
                    )
        run.error = result.error
        if self.persistence:
            for event in result.events:
                self.persistence.record_event(run.id, event.event_type, event.data, task_id)
            for node in compiled.nodes:
                node_result = result.node_outputs.get(node.node.id)
                output_json = node_result.model_dump() if node_result else {}
                refs = list(node_result.outputs.values()) if node_result else []
                persisted_node_run_id = self.persistence.save_node_run(
                    run.id,
                    node.node.id,
                    node.node.tool_name,
                    status=result.node_statuses.get(node.node.id, "pending"),
                    output_json=output_json,
                    artifact_ids=[ref.id for ref in refs],
                    worker_name="backend-local",
                    completed_at=datetime.now(UTC),
                )
                for ref in refs:
                    if ref.id not in self.artifact_store.records:
                        # Data nodes produce governed layer references, not
                        # new workflow artifact files.
                        continue
                    stored = self.artifact_store.get(ref.id, project_id=project_id)
                    self.persistence.save_artifact(
                        {
                            "id": stored.ref.id,
                            "project_id": stored.project_id,
                            "workflow_run_id": stored.workflow_run_id,
                            # WorkflowArtifact.node_run_id is a database FK;
                            # StoredArtifact.node_run_id is the runtime node key.
                            "node_run_id": persisted_node_run_id,
                            "artifact_type": stored.ref.artifact_type,
                            "format": stored.ref.format,
                            "storage_uri": stored.ref.storage_uri,
                            "layer_id": stored.ref.layer_id,
                            "crs": stored.ref.crs,
                            "geometry_type": stored.ref.geometry_type,
                            "bbox_json": stored.ref.bbox,
                            "size_bytes": stored.ref.metadata.get("size_bytes"),
                            "checksum": stored.ref.metadata.get("checksum"),
                            "metadata_json": {
                                **stored.ref.metadata,
                                "runtime_node_run_id": stored.node_run_id,
                                "provenance": stored.provenance,
                                **published_artifact_metadata.get(stored.ref.id, {}),
                            },
                            "temporary": stored.temporary,
                            "created_at": stored.created_at,
                            "expires_at": stored.expires_at,
                        }
                    )
            for node in definition.nodes:
                if node.id in compiled.disabled_node_ids:
                    self.persistence.save_node_run(
                        run.id,
                        node.id,
                        node.tool_name,
                        status="skipped",
                        worker_name="backend-local",
                        completed_at=datetime.now(UTC),
                    )
            self.persistence.update_run(
                run.id,
                status=run.status,
                progress=run.progress,
                output_artifacts_json=run.artifacts,
                execution_context_json=self._execution_context(
                    definition, executor="local", local_state=run.local_state
                ),
                error_message=run.error,
                completed_at=run.completed_at,
                duration_ms=run.duration_ms,
            )
        return run

    def resume(self, run_id: str) -> WorkflowRunState:
        run = self.get_run(run_id)
        if run is None:
            raise KeyError(f"workflow run not found: {run_id}")
        if self.persistence is None:
            run.status = "running"
            return run
        snapshot = self.persistence.load_run_snapshot(run_id)
        if snapshot is None:
            raise KeyError(f"workflow run not found: {run_id}")
        initial_statuses = {
            item["node_id"]: "completed" if item["status"] == "completed" else "pending"
            for item in snapshot["nodes"]
        }
        if self.settings.workflow_executor.lower() != "celery":
            raise WorkerUnavailable("workflow resume requires Celery executor")
        layers_json = snapshot["run"]["execution_context_json"].get("layers", [])
        self._set_gis_local_state(
            run,
            "resume",
            recovery_count=int(run.local_state.get("gis", {}).get("recovery_count", 0)) + 1,
        )
        worker_task_id = self._celery_executor().enqueue_workflow(
            workflow_run_id=run_id,
            workflow=snapshot["definition"].model_dump(),
            project_id=run.project_id,
            layers=layers_json,
            input_values=snapshot["run"]["input_bindings_json"] or {},
            initial_statuses=initial_statuses,
        )
        self.persistence.update_run(
            run_id,
            status="queued",
            execution_context_json=self._execution_context(
                snapshot["definition"],
                executor="celery",
                worker_task_id=worker_task_id,
                layers=layers_json,
                local_state=run.local_state,
            ),
            error_message=None,
        )
        self.persistence.record_event(
            run_id,
            "workflow.resumed",
            {"run_id": run_id, "worker_task_id": worker_task_id},
        )
        run.status = "queued"
        run.executor = "celery"
        run.worker_task_id = worker_task_id
        return run

    def confirm(self, run_id: str) -> WorkflowRunState:
        run = self.get_run(run_id)
        if run is None:
            raise KeyError(f"workflow run not found: {run_id}")
        if run.status != "waiting_user":
            raise ValueError(f"workflow run is not waiting for confirmation: {run_id}")
        resumed = self.resume(run_id)
        if self.persistence:
            self.persistence.record_event(
                run_id,
                "workflow.confirmed",
                {"run_id": run_id},
            )
        return resumed

    def cancel(self, run_id: str) -> WorkflowRunState:
        run = self.get_run(run_id)
        if run is None:
            raise KeyError(f"workflow run not found: {run_id}")
        self._set_gis_local_state(run, "cancelled")
        if self.persistence:
            snapshot = self.persistence.load_run_snapshot(run_id)
            persisted_context = dict(
                (snapshot or {}).get("run", {}).get("execution_context_json") or {}
            )
            persisted_context["local_state"] = run.local_state
            self.persistence.update_run(
                run_id,
                status="cancelled",
                cancel_requested=True,
                execution_context_json=persisted_context,
            )
            self.persistence.record_event(run_id, "workflow.cancel_requested", {"run_id": run_id})
        if run.worker_task_id and self.settings.workflow_executor.lower() == "celery":
            self._celery_executor().revoke_pending(run.worker_task_id)
        run.status = "cancelled"
        run.error = "workflow cancellation requested"
        return run

    def pause(self, run_id: str) -> WorkflowRunState:
        run = self.get_run(run_id)
        if run is None:
            raise KeyError(f"workflow run not found: {run_id}")
        self._set_gis_local_state(run, "waiting_user")
        if self.persistence:
            snapshot = self.persistence.load_run_snapshot(run_id)
            persisted_context = dict(
                (snapshot or {}).get("run", {}).get("execution_context_json") or {}
            )
            persisted_context["local_state"] = run.local_state
            self.persistence.update_run(
                run_id,
                status="waiting_user",
                pause_requested=True,
                execution_context_json=persisted_context,
            )
            self.persistence.record_event(run_id, "workflow.waiting_user", {"run_id": run_id})
        run.status = "waiting_user"
        return run
