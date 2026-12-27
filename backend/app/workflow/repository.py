"""Workflow definition and run persistence operations."""

from __future__ import annotations

import builtins
import hashlib
from typing import Any
from uuid import uuid4

from app.workflow.schemas import LayerDescriptor, WorkflowDefinition
from app.workflow.state import WorkflowRunState
from app.workflow.validators import ValidationContext


class WorkflowRepositoryMixin:
    def save(self, definition: WorkflowDefinition) -> WorkflowDefinition:
        existing = self.workflows.get(definition.workflow_id)
        if existing is None and self.persistence is not None:
            # A stateless API instance may not have the workflow in its local
            # cache.  Load the durable current version before assigning the
            # next version number.
            existing = self.get(definition.workflow_id)
        if existing:
            definition = definition.model_copy(update={"version": existing.version + 1})
        if self.persistence:
            self.persistence.save_definition(definition)
        # Update the process-local catalog only after the durable write
        # succeeds.  A 409/version conflict must not poison this instance's
        # cache with a definition that was never persisted.
        self.workflows[definition.workflow_id] = definition
        self.workflow_status[definition.workflow_id] = "draft"
        self.search.add(definition)
        return definition

    def get(self, workflow_id: str) -> WorkflowDefinition | None:
        definition = self.workflows.get(workflow_id)
        if definition is not None or self.persistence is None:
            return definition
        try:
            definition = self.persistence.load_definition(workflow_id)
        except KeyError:
            return None
        self.workflows[workflow_id] = definition
        self.workflow_status.setdefault(workflow_id, "draft")
        self.search.add(definition)
        return definition

    def list(self, project_id: str | None = None) -> builtins.list[WorkflowDefinition]:
        if self.persistence:
            for record in self.persistence.list_definition_records(project_id):
                definition = record["definition"]
                self.workflows[definition.workflow_id] = definition
                self.workflow_status[definition.workflow_id] = record.get("status", "draft")
                self.search.add(definition)
        return [
            workflow
            for workflow in self.workflows.values()
            if project_id is None or workflow.project_id == project_id
        ]

    def list_records(
        self,
        project_id: str | None = None,
        *,
        include_archived: bool = False,
    ) -> builtins.list[dict[str, Any]]:
        if self.persistence:
            records = self.persistence.list_definition_records(
                project_id, include_archived=include_archived
            )
            for record in records:
                definition = record["definition"]
                self.workflows[definition.workflow_id] = definition
                self.workflow_status[definition.workflow_id] = record.get("status", "draft")
                self.search.add(definition)
            return records
        return [
            {
                "definition": item,
                "status": self.workflow_status.get(item.workflow_id, "draft"),
                "updated_at": None,
                "version": item.version,
            }
            for item in self.list(project_id)
        ]

    def get_record(
        self, workflow_id: str, *, include_archived: bool = False
    ) -> dict[str, Any] | None:
        if self.persistence:
            record = self.persistence.get_definition_record(
                workflow_id, include_archived=include_archived
            )
            if record:
                definition = record["definition"]
                self.workflows[definition.workflow_id] = definition
                self.workflow_status[definition.workflow_id] = record.get("status", "draft")
                self.search.add(definition)
            return record
        definition = self.get(workflow_id)
        return (
            {
                "definition": definition,
                "status": self.workflow_status.get(workflow_id, "draft"),
                "updated_at": None,
            }
            if definition
            else None
        )

    def archive(self, workflow_id: str) -> bool:
        if self.persistence:
            archived = self.persistence.archive_definition(workflow_id)
        else:
            archived = workflow_id in self.workflows
        if archived:
            self.workflows.pop(workflow_id, None)
            self.workflow_status[workflow_id] = "archived"
        return archived

    def restore(self, workflow_id: str) -> WorkflowDefinition | None:
        """Restore an archived workflow as a draft without changing its history."""

        if self.persistence:
            record = self.persistence.get_definition_record(workflow_id, include_archived=True)
            if record is None or record.get("status") != "archived":
                return None
            if not self.persistence.set_definition_status(workflow_id, "draft"):
                return None
            definition = record["definition"]
        else:
            definition = self.workflows.get(workflow_id)
        if definition is not None:
            self.workflows[workflow_id] = definition
            self.workflow_status[workflow_id] = "draft"
            self.search.add(definition)
        return definition

    def copy(self, workflow_id: str, *, created_by: str = "system") -> WorkflowDefinition | None:
        """Create an independent draft copy with a new durable identity."""

        definition = self.get(workflow_id)
        if definition is None:
            return None
        copy_definition = definition.model_copy(
            deep=True,
            update={
                "workflow_id": f"workflow_{uuid4().hex[:16]}",
                "version": 1,
                "name": f"{definition.name}（副本）",
                "created_by": created_by,
                "source_type": "template",
            },
        )
        return self.save(copy_definition)

    def publish(self, workflow_id: str) -> WorkflowDefinition | None:
        """Validate then publish the current version; invalid definitions stay draft."""

        definition = self.get(workflow_id)
        if definition is None:
            return None
        validation = self.validator.validate(
            definition,
            ValidationContext(
                project_id=definition.project_id,
                user_id=definition.created_by,
                permissions={"*", "gis.vector.execute", "gis.raster.execute"},
                allow_unbound_layers=True,
            ),
        )
        if not validation.valid:
            raise ValueError("; ".join(issue.message for issue in validation.errors))
        if self.persistence:
            self.persistence.set_definition_status(workflow_id, "published")
        self.workflow_status[workflow_id] = "published"
        return definition

    def get_run(self, run_id: str) -> WorkflowRunState | None:
        if self.persistence:
            snapshot = self.persistence.load_run_snapshot(run_id)
            if snapshot is not None:
                run = self._run_from_snapshot(snapshot)
                self.runs[run_id] = run
                return run
        return self.runs.get(run_id)

    def list_runs(self, project_id: str | None = None) -> builtins.list[WorkflowRunState]:
        if self.persistence:
            snapshots = self.persistence.list_run_snapshots(project_id)
            for snapshot in snapshots:
                run = self._run_from_snapshot(snapshot)
                self.runs[run.id] = run
        return [
            run for run in self.runs.values() if project_id is None or run.project_id == project_id
        ]

    def list_events(
        self, run_id: str, after_sequence: int = 0
    ) -> builtins.list[dict[str, Any]]:
        if self.persistence:
            if self.persistence.load_run_snapshot(run_id) is None:
                raise KeyError(f"workflow run not found: {run_id}")
            return self.persistence.list_events(run_id, after_sequence)
        run = self.runs.get(run_id)
        if run is None:
            raise KeyError(f"workflow run not found: {run_id}")
        return [
            {"sequence": index, "event_type": event["event_type"], "data": event["data"]}
            for index, event in enumerate(run.events, start=1)
            if index > after_sequence
        ]

    def _run_from_snapshot(self, snapshot: dict[str, Any]) -> WorkflowRunState:
        record = snapshot["run"]
        artifact_statuses = {
            item["id"]: self._artifact_status(item) for item in snapshot["artifacts"]
        }
        artifacts = {
            name: {
                **ref,
                "availability": artifact_statuses.get(ref.get("id"), "unknown"),
            }
            for name, ref in (record["output_artifacts_json"] or {}).items()
        }
        return WorkflowRunState(
            id=record["id"],
            definition=snapshot["definition"],
            project_id=record["project_id"],
            status=record["status"],
            progress=record["progress"] or 0,
            node_statuses={item["node_id"]: item["status"] for item in snapshot["nodes"]},
            artifacts=artifacts,
            layers=[
                LayerDescriptor(
                    id=item["layer_id"],
                    project_id=item["project_id"],
                    name=str(
                        (item.get("metadata") or {}).get("layer_name")
                        or f"{snapshot['definition'].name} - {item['id']}"
                    ),
                    layer_type=item["artifact_type"],
                    crs=item["crs"],
                    geometry_type=item["geometry_type"],
                    format=item["format"],
                    storage_uri=item["storage_uri"],
                    bbox=item["bbox"],
                    metadata={
                        "is_ai": True,
                        "source": "workflow",
                        "workflow_run_id": item["workflow_run_id"],
                        "node_run_id": item["node_run_id"],
                        "artifact_id": item["id"],
                        "layer_name": (item.get("metadata") or {}).get("layer_name"),
                        "output_level": (item.get("metadata") or {}).get("output_level"),
                        "is_final": (item.get("metadata") or {}).get("is_final"),
                        "visible": (item.get("metadata") or {}).get("visible"),
                        "availability": artifact_statuses.get(item["id"], "unknown"),
                        "provenance": item["metadata"].get("provenance", {}),
                    },
                )
                for item in snapshot["artifacts"]
                if item["layer_id"] and item["artifact_type"] in {"vector", "raster"}
            ],
            events=[
                {"event_type": item["event_type"], "data": item["data"]}
                for item in snapshot["events"]
            ],
            error=record["error_message"],
            executor=(record["execution_context_json"] or {}).get("executor", "local"),
            worker_task_id=(record["execution_context_json"] or {}).get("worker_task_id"),
            worker_name=(record["execution_context_json"] or {}).get("worker_name"),
            local_state=(record["execution_context_json"] or {}).get("local_state", {}),
            started_at=record.get("started_at"),
            completed_at=record.get("completed_at"),
            duration_ms=record.get("duration_ms"),
        )

    def _artifact_status(self, artifact: dict[str, Any]) -> str:
        try:
            path = self.artifact_store.path_for_external(artifact["id"])
        except FileNotFoundError:
            return "missing"
        expected = artifact.get("checksum")
        if expected:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != expected:
                return "broken"
        return "healthy"
