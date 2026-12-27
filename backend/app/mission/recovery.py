from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.mission.runtime import MissionRepository


class ChildRuntimeStatus(BaseModel):
    status: Literal["running", "waiting_user", "completed", "failed", "cancelled", "unknown"]
    output: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None


class MissionRecoveryResult(BaseModel):
    reconciled: bool
    completed_steps: list[str] = Field(default_factory=list)
    failed_steps: list[str] = Field(default_factory=list)
    uncertain_steps: list[str] = Field(default_factory=list)
    retryable_steps: list[str] = Field(default_factory=list)


class MissionRecoveryService:
    """Restart recovery reads Mission DB and asks each child Runtime for truth."""

    def __init__(self, repository: MissionRepository) -> None:
        self.repository = repository

    def should_dispatch(self, delegation_id: str) -> bool:
        delegation = self.repository.get_delegation(delegation_id)
        if delegation is None:
            return True
        return delegation["status"] not in {"completed", "running", "waiting_user"}

    def reconcile(
        self,
        run_id: str,
        child_status_resolver: Callable[[dict[str, Any]], ChildRuntimeStatus],
    ) -> MissionRecoveryResult:
        snapshot = self.repository.get_run_snapshot(run_id)
        if snapshot is None:
            raise KeyError(f"mission run not found: {run_id}")
        completed: list[str] = []
        failed: list[str] = []
        uncertain: list[str] = []
        retryable: list[str] = []
        for step_key, step in snapshot["steps"].items():
            if step["status"] not in {"running", "waiting_dependency"}:
                continue
            definition = self.repository.get_step_definition(run_id, step_key)
            delegation_id = definition.get("delegation_id")
            delegation = self.repository.get_delegation(delegation_id) if delegation_id else None
            refs = (delegation or {}).get("result", {}).get("child_runtime_refs", {})
            status = child_status_resolver(refs)
            if status.status == "completed":
                self.repository.set_step_status(run_id, step_key, "completed", output=status.output)
                completed.append(step_key)
            elif status.status == "failed":
                self.repository.set_step_status(
                    run_id,
                    step_key,
                    "failed",
                    error_code=status.error_code,
                    error_message=status.error_message,
                )
                failed.append(step_key)
            elif status.status == "unknown":
                self.repository.set_step_status(
                    run_id,
                    step_key,
                    "waiting_dependency",
                    error_code=status.error_code or "CHILD_UNKNOWN_OUTCOME",
                    error_message=status.error_message or "Child Runtime outcome is uncertain",
                )
                uncertain.append(step_key)
            elif status.status == "waiting_user":
                self.repository.set_step_status(run_id, step_key, "waiting_user")
            elif status.status == "cancelled":
                self.repository.set_step_status(run_id, step_key, "cancelled")
            else:
                retryable.append(step_key)
        return MissionRecoveryResult(
            reconciled=True,
            completed_steps=completed,
            failed_steps=failed,
            uncertain_steps=uncertain,
            retryable_steps=retryable,
        )
