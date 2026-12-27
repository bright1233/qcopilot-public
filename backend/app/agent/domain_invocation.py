"""Transport contracts between the global Copilot graph and domain runtimes."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DomainInvocation(BaseModel):
    """The minimal, auditable input sent to a domain Agent/Orchestrator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str = Field(min_length=1, max_length=96)
    task_id: str = Field(min_length=1, max_length=96)
    project_id: str = Field(min_length=1, max_length=64)
    user_id: str | None = Field(default=None, max_length=96)
    domain: str = Field(min_length=1, max_length=64)
    permission_snapshot_ref: dict[str, Any] = Field(default_factory=dict)
    memory_refs: list[dict[str, Any]] = Field(default_factory=list)
    input_refs: list[str] = Field(default_factory=list)
    budget: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=300, ge=1, le=86_400)
    idempotency_key: str = Field(min_length=1, max_length=255)


class DomainResult(BaseModel):
    """The structured result returned to global state; large bodies stay external."""

    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "completed",
        "failed",
        "waiting_user",
        "waiting_dependency",
        "running",
    ]
    summary: str = ""
    output_refs: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    artifact_refs: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    error_code: str | None = None
    usage: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def failed_result_has_error_code(self) -> DomainResult:
        if self.status == "failed" and not self.error_code:
            raise ValueError("failed DomainResult requires error_code")
        return self


__all__ = ["DomainInvocation", "DomainResult"]
