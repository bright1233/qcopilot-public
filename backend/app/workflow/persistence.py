from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import (
    Layer,
    Workflow,
    WorkflowArtifact,
    WorkflowEvent,
    WorkflowNodeRun,
    WorkflowPlanningAudit,
    WorkflowRun,
    WorkflowVersion,
)
from app.db.session import build_engine
from app.workflow.schemas import WorkflowDefinition


class WorkflowVersionConflictError(ValueError):
    """Raised when a caller attempts to mutate an immutable workflow version."""


class WorkflowPersistence:
    """PostgreSQL persistence adapter; the runtime remains independent of ORM sessions."""

    def __init__(self, database_url: str, *, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        engine = build_engine(database_url, settings=self.settings)
        self.engine = engine
        self.session_factory = sessionmaker(
            bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    def check_connection(self) -> None:
        """Fail closed when PostgreSQL persistence is configured but unavailable."""

        with self.session_factory() as session:
            session.execute(text("select 1"))

    def repository_name(self) -> str:
        return "postgres"

    @staticmethod
    def _redact_planning_json(value: Any) -> Any:
        """Remove runtime paths/endpoints before storing a planning audit."""

        sensitive = {
            "storage_uri",
            "feature_endpoint",
            "raster_endpoint",
            "connection_ref",
            "asset_path",
            "filename",
            "handler",
            "execution_backend",
        }
        if isinstance(value, dict):
            return {
                key: WorkflowPersistence._redact_planning_json(item)
                for key, item in value.items()
                if key not in sensitive
            }
        if isinstance(value, list):
            return [WorkflowPersistence._redact_planning_json(item) for item in value]
        return value

    def record_planning_audit(
        self,
        *,
        audit_id: str,
        goal: str,
        project_id: str,
        user_id: str,
        selected_layer_ids: list[str],
        conversation_id: str | None,
        preferred_workflow_id: str | None,
        result: Any,
    ) -> str:
        """Persist the decision path without making execution depend on it."""

        now = datetime.now(UTC)
        workflow = result.workflow.model_dump(mode="json") if result.workflow else {}
        validation = result.validation.model_dump(mode="json") if result.validation else {}
        candidates = [item.model_dump(mode="json") for item in result.candidates]
        with self.session_factory() as session:
            session.add(
                WorkflowPlanningAudit(
                    id=audit_id,
                    project_id=project_id,
                    conversation_id=conversation_id,
                    user_id=user_id,
                    goal=goal,
                    selected_layer_ids=selected_layer_ids,
                    preferred_workflow_id=result.selected_workflow_id or preferred_workflow_id,
                    selected_workflow_id=result.selected_workflow_id,
                    selected_workflow_version=result.selected_workflow_version,
                    status=result.status,
                    source=result.source,
                    planning_engine=result.planning_engine,
                    repair_attempts=result.repair_attempts,
                    candidates_json=self._redact_planning_json(candidates),
                    workflow_json=self._redact_planning_json(workflow),
                    validation_json=self._redact_planning_json(validation),
                    missing_inputs_json=list(result.missing_inputs),
                    created_at=now,
                )
            )
            session.commit()
        return audit_id

    def list_planning_audits(
        self, project_id: str, *, user_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            query = select(WorkflowPlanningAudit).where(
                WorkflowPlanningAudit.project_id == project_id
            )
            if user_id:
                query = query.where(WorkflowPlanningAudit.user_id == user_id)
            rows = session.scalars(
                query.order_by(WorkflowPlanningAudit.created_at.desc()).limit(limit)
            ).all()
            return [
                {
                    "audit_id": item.id,
                    "project_id": item.project_id,
                    "conversation_id": item.conversation_id,
                    "user_id": item.user_id,
                    "goal": item.goal,
                    "selected_layer_ids": item.selected_layer_ids,
                    "preferred_workflow_id": item.preferred_workflow_id,
                    "selected_workflow_id": item.selected_workflow_id,
                    "selected_workflow_version": item.selected_workflow_version,
                    "status": item.status,
                    "source": item.source,
                    "planning_engine": item.planning_engine,
                    "repair_attempts": item.repair_attempts,
                    "candidates": item.candidates_json,
                    "workflow": item.workflow_json,
                    "validation": item.validation_json,
                    "missing_inputs": item.missing_inputs_json,
                    "created_at": item.created_at,
                }
                for item in rows
            ]

    def save_definition(self, definition: WorkflowDefinition) -> None:
        now = datetime.now(UTC)
        with self.session_factory() as session:
            # Lock the catalog row while assigning the next version.  This
            # prevents two API instances from both creating the same version.
            workflow = session.get(Workflow, definition.workflow_id, with_for_update=True)
            if workflow is None:
                workflow = Workflow(
                    id=definition.workflow_id,
                    project_id=definition.project_id,
                    name=definition.name,
                    description=definition.description,
                    scope_type="project",
                    created_by=definition.created_by,
                    source_type=definition.source_type,
                    current_version=definition.version,
                    version=definition.version,
                    status="draft",
                    definition=definition.model_dump(),
                    created_at=now,
                    updated_at=now,
                )
                session.add(workflow)
            else:
                # Published definitions are immutable snapshots.  A caller
                # must create a new version (or an independent draft) before
                # changing the graph.  This also prevents an execution or an
                # autosave from silently rewriting the version used for audit.
                if definition.version <= workflow.current_version:
                    existing_version = session.scalar(
                        select(WorkflowVersion).where(
                            WorkflowVersion.workflow_id == definition.workflow_id,
                            WorkflowVersion.version == definition.version,
                        )
                    )
                    if workflow.status == "published" or (
                        existing_version is not None and existing_version.published
                    ):
                        raise WorkflowVersionConflictError(
                            "workflow "
                            f"{definition.workflow_id} version {definition.version} is immutable"
                        )
                    raise WorkflowVersionConflictError(
                        "workflow "
                        f"{definition.workflow_id} version must be greater than "
                        f"{workflow.current_version}"
                    )
                workflow.current_version = definition.version
                workflow.version = definition.version
                workflow.status = "draft"
                workflow.updated_at = now
            version = session.scalar(
                select(WorkflowVersion).where(
                    WorkflowVersion.workflow_id == definition.workflow_id,
                    WorkflowVersion.version == definition.version,
                )
            )
            if version is None:
                session.add(
                    WorkflowVersion(
                        id=f"workflow_version_{uuid4().hex[:16]}",
                        workflow_id=definition.workflow_id,
                        version=definition.version,
                        definition_json=definition.model_dump(),
                        validated=False,
                        validation_result_json={},
                        created_by=definition.created_by,
                        created_at=now,
                        published=False,
                    )
                )
            else:
                # A draft version may be retried before publication, but a
                # published row must never be overwritten in place.
                if version.published:
                    raise WorkflowVersionConflictError(
                        "workflow "
                        f"{definition.workflow_id} version {definition.version} is immutable"
                    )
                version.definition_json = definition.model_dump()
                version.created_by = definition.created_by
            session.commit()

    def load_definition(self, workflow_id: str, version: int | None = None) -> WorkflowDefinition:
        with self.session_factory() as session:
            query = select(WorkflowVersion).where(WorkflowVersion.workflow_id == workflow_id)
            if version is not None:
                query = query.where(WorkflowVersion.version == version)
            row = session.scalar(query.order_by(WorkflowVersion.version.desc()).limit(1))
            if row is None:
                raise KeyError(f"workflow definition not found: {workflow_id}")
            return WorkflowDefinition.model_validate(row.definition_json)

    def list_definition_records(
        self,
        project_id: str | None = None,
        *,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        """Load workflow definitions together with durable catalog metadata."""

        with self.session_factory() as session:
            query = select(Workflow).order_by(Workflow.updated_at.desc(), Workflow.id)
            if not include_archived:
                query = query.where(Workflow.status != "archived")
            if project_id is not None:
                query = query.where(Workflow.project_id == project_id)
            rows = session.scalars(query).all()
            records: list[dict[str, Any]] = []
            for workflow in rows:
                version = session.scalar(
                    select(WorkflowVersion)
                    .where(WorkflowVersion.workflow_id == workflow.id)
                    .order_by(WorkflowVersion.version.desc())
                    .limit(1)
                )
                definition_json = version.definition_json if version else workflow.definition
                try:
                    definition = WorkflowDefinition.model_validate(definition_json)
                except Exception:
                    # A malformed legacy record is not exposed as a fake workflow.
                    continue
                records.append(
                    {
                        "definition": definition,
                        "status": workflow.status,
                        "updated_at": workflow.updated_at,
                        "created_at": workflow.created_at,
                        "version": workflow.current_version,
                    }
                )
            return records

    def get_definition_record(
        self, workflow_id: str, *, include_archived: bool = False
    ) -> dict[str, Any] | None:
        records = self.list_definition_records(include_archived=include_archived)
        return next(
            (item for item in records if item["definition"].workflow_id == workflow_id),
            None,
        )

    def archive_definition(self, workflow_id: str) -> bool:
        """Archive a workflow without deleting its durable execution history."""

        with self.session_factory() as session:
            workflow = session.get(Workflow, workflow_id, with_for_update=True)
            if workflow is None:
                return False
            workflow.status = "archived"
            workflow.updated_at = datetime.now(UTC)
            session.commit()
            return True

    def set_definition_status(self, workflow_id: str, status: str) -> bool:
        """Update catalog status and the publication flag of the latest version."""

        with self.session_factory() as session:
            workflow = session.get(Workflow, workflow_id, with_for_update=True)
            if workflow is None:
                return False
            workflow.status = status
            workflow.updated_at = datetime.now(UTC)
            if status == "published":
                versions = session.scalars(
                    select(WorkflowVersion).where(WorkflowVersion.workflow_id == workflow_id)
                ).all()
                latest_version = max(versions, key=lambda item: item.version, default=None)
                for version in versions:
                    version.published = version is latest_version
                    if version is latest_version:
                        version.validated = True
            session.commit()
            return True

    def create_run(
        self,
        run_id: str,
        definition: WorkflowDefinition,
        *,
        project_id: str,
        task_id: str | None = None,
        input_bindings: dict[str, Any] | None = None,
        execution_context: dict[str, Any] | None = None,
    ) -> None:
        with self.session_factory() as session:
            session.add(
                WorkflowRun(
                    id=run_id,
                    workflow_id=definition.workflow_id,
                    workflow_version=definition.version,
                    definition_json=definition.model_dump(mode="json"),
                    project_id=project_id,
                    task_id=task_id,
                    status="pending",
                    progress=0,
                    created_by=definition.created_by,
                    input_bindings_json=input_bindings or {},
                    output_artifacts_json={},
                    execution_context_json=execution_context or {},
                    timeout_seconds=self.settings.workflow_run_timeout_seconds,
                    last_transition_at=datetime.now(UTC),
                    created_at=datetime.now(UTC),
                )
            )
            session.commit()

    def update_run(self, run_id: str, **changes: Any) -> None:
        with self.session_factory() as session:
            run = session.get(WorkflowRun, run_id)
            if run is None:
                return
            if "status" in changes and changes["status"] != run.status:
                changes.setdefault("last_transition_at", datetime.now(UTC))
            for key, value in changes.items():
                if hasattr(run, key):
                    setattr(run, key, value)
            session.commit()

    def heartbeat_run(
        self,
        run_id: str,
        *,
        node_id: str | None = None,
        worker_task_id: str | None = None,
        worker_name: str | None = None,
        lease_seconds: int | None = None,
    ) -> None:
        """Renew a workflow lease using a fresh short database transaction."""

        now = datetime.now(UTC)
        expires_at = now + timedelta(
            seconds=max(30, lease_seconds or self.settings.run_lease_seconds)
        )
        with self.session_factory() as session:
            run = session.get(WorkflowRun, run_id)
            if run is None or run.status in {"completed", "failed", "cancelled", "timed_out"}:
                return
            run.heartbeat_at = now
            run.lease_expires_at = expires_at
            if worker_task_id:
                run.worker_task_id = worker_task_id
            if worker_name:
                run.worker_name = worker_name
            if node_id:
                node = session.scalar(
                    select(WorkflowNodeRun).where(
                        WorkflowNodeRun.workflow_run_id == run_id,
                        WorkflowNodeRun.node_id == node_id,
                    )
                )
                if node and node.status not in {"completed", "failed", "cancelled", "timed_out"}:
                    node.heartbeat_at = now
                    node.lease_expires_at = expires_at
            session.commit()

    def load_run_snapshot(self, run_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            run = session.get(WorkflowRun, run_id)
            if run is None:
                return None
            try:
                definition = (
                    WorkflowDefinition.model_validate(run.definition_json)
                    if run.definition_json
                    else self.load_definition(run.workflow_id, run.workflow_version)
                )
            except (KeyError, ValidationError):
                # Runs created before immutable snapshots were introduced may
                # point to a temporary/archived definition that no longer
                # exists.  They cannot be safely reconstructed, but one stale
                # row must not make project context and artifact inventories
                # fail for every newer run.
                return None
            nodes = session.scalars(
                select(WorkflowNodeRun)
                .where(WorkflowNodeRun.workflow_run_id == run_id)
                .order_by(WorkflowNodeRun.node_id)
            ).all()
            artifacts = session.scalars(
                select(WorkflowArtifact)
                .where(WorkflowArtifact.workflow_run_id == run_id)
                .order_by(WorkflowArtifact.created_at)
            ).all()
            events = session.scalars(
                select(WorkflowEvent)
                .where(WorkflowEvent.workflow_run_id == run_id)
                .order_by(WorkflowEvent.sequence)
            ).all()
            return {
                "definition": definition,
                "run": {
                    "id": run.id,
                    "project_id": run.project_id,
                    "task_id": run.task_id,
                    "status": run.status,
                    "progress": run.progress,
                    "input_bindings_json": run.input_bindings_json,
                    "output_artifacts_json": run.output_artifacts_json,
                    "error_message": run.error_message,
                    "execution_context_json": run.execution_context_json,
                    "cancel_requested": run.cancel_requested,
                    "pause_requested": run.pause_requested,
                    "started_at": run.started_at,
                    "completed_at": run.completed_at,
                    "duration_ms": run.duration_ms,
                    "created_at": run.created_at,
                },
                "nodes": [
                    {
                        "node_id": item.node_id,
                        "tool_name": item.tool_name,
                        "status": item.status,
                        "worker_task_id": item.worker_task_id,
                        "worker_name": item.worker_name,
                        "attempt": item.attempt,
                        "started_at": item.started_at,
                        "completed_at": item.completed_at,
                        "duration_ms": item.duration_ms,
                        "output_json": item.output_json,
                        "artifact_ids": item.artifact_ids,
                        "error_message": item.error_message,
                    }
                    for item in nodes
                ],
                "artifacts": [
                    {
                        "id": item.id,
                        "project_id": item.project_id,
                        "workflow_run_id": item.workflow_run_id,
                        "node_run_id": item.node_run_id,
                        "artifact_type": item.artifact_type,
                        "format": item.format,
                        "storage_uri": item.storage_uri,
                        "layer_id": item.layer_id,
                        "crs": item.crs,
                        "geometry_type": item.geometry_type,
                        "bbox": item.bbox_json,
                        "size_bytes": item.size_bytes,
                        "checksum": item.checksum,
                        "metadata": item.metadata_json,
                        "temporary": item.temporary,
                        "created_at": item.created_at,
                        "expires_at": item.expires_at,
                    }
                    for item in artifacts
                ],
                "events": [
                    {
                        "event_type": item.event_type,
                        "data": item.data_json,
                        "sequence": item.sequence,
                        "created_at": item.created_at,
                    }
                    for item in events
                ],
            }

    def get_artifact(self, artifact_id: str, *, project_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            item = session.get(WorkflowArtifact, artifact_id)
            if item is None or item.project_id != project_id:
                return None
            return {
                "id": item.id,
                "project_id": item.project_id,
                "workflow_run_id": item.workflow_run_id,
                "node_run_id": item.node_run_id,
                "artifact_type": item.artifact_type,
                "format": item.format,
                "storage_uri": item.storage_uri,
                "layer_id": item.layer_id,
                "crs": item.crs,
                "geometry_type": item.geometry_type,
                "bbox": item.bbox_json,
                "size_bytes": item.size_bytes,
                "checksum": item.checksum,
                "metadata": item.metadata_json,
                "temporary": item.temporary,
                "created_at": item.created_at,
                "expires_at": item.expires_at,
            }

    def list_run_snapshots(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            query = select(WorkflowRun).order_by(WorkflowRun.created_at)
            if project_id is not None:
                query = query.where(WorkflowRun.project_id == project_id)
            run_ids = [item.id for item in session.scalars(query).all()]
        snapshots = [self.load_run_snapshot(run_id) for run_id in run_ids]
        return [item for item in snapshots if item is not None]

    def save_node_run(self, run_id: str, node_id: str, tool_name: str, **changes: Any) -> str:
        with self.session_factory() as session:
            node_run = session.scalar(
                select(WorkflowNodeRun).where(
                    WorkflowNodeRun.workflow_run_id == run_id,
                    WorkflowNodeRun.node_id == node_id,
                )
            )
            if node_run is None:
                node_run = WorkflowNodeRun(
                    id=f"workflow_node_run_{uuid4().hex[:16]}",
                    workflow_run_id=run_id,
                    node_id=node_id,
                    tool_name=tool_name,
                )
                session.add(node_run)
            if "status" in changes and changes["status"] != node_run.status:
                changes.setdefault("last_transition_at", datetime.now(UTC))
            changes.setdefault("max_attempts", changes.get("max_attempts", 3))
            for key, value in changes.items():
                if hasattr(node_run, key):
                    setattr(node_run, key, value)
            session.commit()
            return node_run.id

    def save_artifact(self, artifact: dict[str, Any]) -> None:
        with self.session_factory() as session:
            existing = session.get(WorkflowArtifact, artifact["id"])
            if existing is None:
                session.add(WorkflowArtifact(**artifact))
            else:
                for key, value in artifact.items():
                    if key != "id" and hasattr(existing, key):
                        setattr(existing, key, value)
            session.commit()

    def publish_workflow_layer(
        self,
        *,
        project_id: str,
        layer_id: str,
        name: str,
        layer_type: str,
        visible: bool,
        metadata: dict[str, Any],
    ) -> None:
        """Materialize a workflow artifact in the durable project layer catalog.

        ``workflow_artifacts`` is the immutable file/provenance inventory;
        ``layers`` is the user-facing project catalog.  Keeping this upsert
        idempotent makes retries and worker redelivery safe.
        """

        metadata = dict(metadata)
        if layer_type == "vector":
            metadata.setdefault(
                "feature_endpoint",
                f"/api/v1/projects/{project_id}/layers/{layer_id}/features",
            )
        elif layer_type == "raster":
            metadata.setdefault(
                "raster_endpoint",
                f"/api/v1/projects/{project_id}/layers/{layer_id}/raster",
            )
        with self.session_factory() as session:
            row = session.get(Layer, layer_id)
            if row is None:
                row = Layer(
                    id=layer_id,
                    project_id=project_id,
                    name=name,
                    layer_type=layer_type,
                    visible=visible,
                    metadata_json=dict(metadata),
                )
                session.add(row)
            else:
                if row.project_id != project_id:
                    raise ValueError(f"workflow layer belongs to another project: {layer_id}")
                row.name = name
                row.layer_type = layer_type
                row.visible = visible
                row.metadata_json = {**dict(row.metadata_json or {}), **metadata}
            session.commit()

    def record_event(
        self, run_id: str, event_type: str, data: dict[str, Any], task_id: str | None = None
    ) -> int:
        with self.session_factory() as session:
            last = session.scalar(
                select(WorkflowEvent.sequence)
                .where(WorkflowEvent.workflow_run_id == run_id)
                .order_by(WorkflowEvent.sequence.desc())
                .limit(1)
            )
            sequence = (last or 0) + 1
            session.add(
                WorkflowEvent(
                    id=f"workflow_event_{uuid4().hex[:16]}",
                    workflow_run_id=run_id,
                    task_id=task_id,
                    sequence=sequence,
                    event_type=event_type,
                    data_json=data,
                    created_at=datetime.now(UTC),
                )
            )
            session.commit()
            return sequence

    def list_events(self, run_id: str, after_sequence: int = 0) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(WorkflowEvent)
                .where(
                    WorkflowEvent.workflow_run_id == run_id,
                    WorkflowEvent.sequence > after_sequence,
                )
                .order_by(WorkflowEvent.sequence)
            ).all()
            return [
                {
                    "sequence": item.sequence,
                    "event_type": item.event_type,
                    "data": item.data_json,
                    "created_at": item.created_at,
                }
                for item in rows
            ]
