"""Workflow service facade for registry, execution and readiness operations."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from app.algorithm.catalog import algorithm_catalog
from app.core.config import Settings, get_settings
from app.runtime.registry import WorkerCapabilityRegistry
from app.workflow.artifacts import ArtifactStore, ResultLayerPublisher
from app.workflow.compiler import WorkflowCompiler
from app.workflow.data_nodes import build_data_execution_result
from app.workflow.generator import (
    ExistingWorkflowSearch,
    WorkflowGenerator,
    WorkflowRepair,
)
from app.workflow.persistence import WorkflowPersistence
from app.workflow.planning import WorkflowPlanningService
from app.workflow.project_inputs import ProjectLayerInputResolver
from app.workflow.raster_tools import RasterCatalog, build_raster_handler
from app.workflow.registry import GISToolRegistry, build_gis_tool_registry
from app.workflow.schemas import ToolExecutionResult, WorkflowDefinition
from app.workflow.state import WorkflowRunState
from app.workflow.validators import WorkflowValidator
from app.workflow.vector_tools import GeoDataCatalog, build_vector_handler

from .diagnostics import WorkflowDiagnosticsMixin
from .execution import WorkflowExecutionMixin
from .repository import WorkflowRepositoryMixin


class GISDispatcher:
    def __init__(self, store: ArtifactStore) -> None:
        self.vector = build_vector_handler(store)
        self.raster = build_raster_handler(store)

    async def __call__(self, node, inputs, params, context) -> ToolExecutionResult:
        if node.node.node_type == "data":
            return build_data_execution_result(node.node)
        # The catalog handler is the execution contract.  For reviewed
        # aliases, adapt the node name to the deployed built-in adapter while
        # keeping the original algorithm id in provenance and workflow JSON.
        runtime_tool_name = str((node.node.metadata or {}).get("runtime_tool_name") or "")
        if runtime_tool_name.startswith("vector."):
            runtime_node = type(node)(
                node=node.node.model_copy(update={"tool_name": runtime_tool_name}),
                dependencies=node.dependencies,
                bindings=node.bindings,
                resource_class=node.resource_class,
                handler=node.handler,
            )
            return self.vector.run(runtime_node, inputs, params, context)
        if runtime_tool_name.startswith("raster."):
            runtime_node = type(node)(
                node=node.node.model_copy(update={"tool_name": runtime_tool_name}),
                dependencies=node.dependencies,
                bindings=node.bindings,
                resource_class=node.resource_class,
                handler=node.handler,
            )
            return self.raster.run(runtime_node, inputs, params, context)
        if node.handler.startswith("vector_tools."):
            method = node.handler.split(".", 1)[1]
            runtime_node = node
            if node.node.tool_name != f"vector.{method}":
                runtime_node = type(node)(
                    node=node.node.model_copy(update={"tool_name": f"vector.{method}"}),
                    dependencies=node.dependencies,
                    bindings=node.bindings,
                    resource_class=node.resource_class,
                    handler=node.handler,
                )
            return self.vector.run(runtime_node, inputs, params, context)
        if node.handler.startswith("raster_tools."):
            method = node.handler.split(".", 1)[1]
            runtime_node = node
            if node.node.tool_name != f"raster.{method}":
                runtime_node = type(node)(
                    node=node.node.model_copy(update={"tool_name": f"raster.{method}"}),
                    dependencies=node.dependencies,
                    bindings=node.bindings,
                    resource_class=node.resource_class,
                    handler=node.handler,
                )
            return self.raster.run(runtime_node, inputs, params, context)
        raise ValueError(f"GIS handler is not registered: {node.node.tool_name}")


class WorkflowService(
    WorkflowDiagnosticsMixin,
    WorkflowRepositoryMixin,
    WorkflowExecutionMixin,
):
    """Coordinates workflow registry, execution, persistence and readiness."""

    def __init__(
        self,
        registry: GISToolRegistry | None = None,
        persistence: WorkflowPersistence | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        if self.settings.is_production_runtime and persistence is None:
            raise RuntimeError("production runtime requires PostgreSQL workflow persistence")
        if (
            self.settings.is_production_runtime
            and self.settings.workflow_executor.lower() != "celery"
        ):
            raise RuntimeError("production runtime requires Celery workflow execution")
        if self.settings.is_production_runtime and not self.settings.workflow_artifact_root.strip():
            raise RuntimeError(
                "production runtime requires QCOPILOT_ARTIFACT_ROOT for workflow artifacts"
            )
        self.registry = registry or build_gis_tool_registry()
        algorithm_catalog.sync_registry(self.registry)
        self.validator = WorkflowValidator(self.registry, self._load_composable_workflow)
        self.search = ExistingWorkflowSearch()
        self.generator = WorkflowGenerator(self.registry, self.validator, self.search)
        self.repair = WorkflowRepair(self.validator)
        self.compiler = WorkflowCompiler(self.registry, self.validator)
        artifact_root = (
            Path(self.settings.workflow_artifact_root)
            if self.settings.workflow_artifact_root
            else None
        )
        self.artifact_store = ArtifactStore(artifact_root)
        self.publisher = ResultLayerPublisher()
        self.dispatcher = GISDispatcher(self.artifact_store)
        self.persistence = persistence
        self.workflows: dict[str, WorkflowDefinition] = {}
        self.workflow_status: dict[str, str] = {}
        self.runs: dict[str, WorkflowRunState] = {}
        self.capability_registry = WorkerCapabilityRegistry()
        self.vector_data = GeoDataCatalog()
        self.raster_data = RasterCatalog()
        self.planner = WorkflowPlanningService(self, settings=self.settings)

    def _load_composable_workflow(
        self, workflow_id: str, version: int | None = None
    ) -> WorkflowDefinition | None:
        """Resolve only published workflow definitions for composition.

        In-memory instances are used by unit tests and local development, so
        their catalog entries are treated as available.  PostgreSQL-backed
        runtimes enforce the published status at the repository boundary.
        """

        if self.persistence:
            record = self.get_record(workflow_id)
            if not record or record.get("status") != "published":
                return None
            definition = record.get("definition")
            if not isinstance(definition, WorkflowDefinition):
                return None
            # Only the catalog's current published version is composable;
            # historical versions stay available for audit/replay.
            if version is not None and definition.version != version:
                return None
            return definition
        definition = self.get(workflow_id)
        if definition is None or (version is not None and definition.version != version):
            return None
        return definition

    async def plan(
        self,
        goal: str,
        *,
        project_id: str,
        selected_layers=None,
        user_id: str = "system",
        permissions: set[str] | None = None,
        conversation_id: str | None = None,
        preferred_workflow_id: str | None = None,
    ):
        """Return a reusable or tool-catalog-generated workflow draft."""

        effective_layers = list(selected_layers or [])
        for layer in effective_layers:
            if layer.project_id != project_id:
                raise ValueError(f"workflow layer belongs to another project: {layer.id}")
        if self.settings.is_production_runtime and effective_layers:
            # The browser may submit descriptors for preview, but planning
            # must use server-governed metadata before choosing a tool or
            # binding a layer.
            effective_layers = ProjectLayerInputResolver().resolve_descriptors(
                project_id, [item.id for item in effective_layers]
            )
        planning_request_id = f"planning_{uuid4().hex[:24]}" if self.persistence else None
        result = await self.planner.plan(
            goal,
            project_id=project_id,
            selected_layers=effective_layers,
            user_id=user_id,
            permissions=permissions,
            conversation_id=conversation_id,
            preferred_workflow_id=preferred_workflow_id,
            planning_request_id=planning_request_id,
        )
        if self.persistence:
            audit_id = planning_request_id or f"planning_{uuid4().hex[:24]}"
            self.persistence.record_planning_audit(
                audit_id=audit_id,
                goal=goal,
                project_id=project_id,
                user_id=user_id,
                selected_layer_ids=[item.id for item in effective_layers],
                conversation_id=conversation_id,
                preferred_workflow_id=preferred_workflow_id,
                result=result,
            )
            # Keep the audit link on the executable definition as well as on
            # the response envelope.  Clients may submit the returned DAG
            # directly (before creating a draft), so run persistence must not
            # depend on the client remembering to copy a side-channel field.
            workflow = result.workflow
            if workflow is not None:
                metadata = dict(workflow.metadata)
                metadata["planning_audit_id"] = audit_id
                workflow = workflow.model_copy(update={"metadata": metadata})
            result = result.model_copy(
                update={"planning_audit_id": audit_id, "workflow": workflow}
            )
        return result


_runtime_settings = get_settings()
_persistence = (
    WorkflowPersistence(_runtime_settings.database_url, settings=_runtime_settings)
    if _runtime_settings.workflow_persistence.lower() == "postgres"
    else None
)
workflow_service = WorkflowService(persistence=_persistence, settings=_runtime_settings)

__all__ = ["GISDispatcher", "WorkflowRunState", "WorkflowService", "workflow_service"]
