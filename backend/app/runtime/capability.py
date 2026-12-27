from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

CapabilityScope = Literal["process", "worker", "queue", "runtime", "service"]
CapabilityStatus = Literal[
    "available", "unavailable", "not_applicable", "unknown", "disabled"
]
CapabilitySource = Literal[
    "process_probe", "worker_probe", "runtime_smoke", "config", "manual_override"
]


def utc_now() -> datetime:
    return datetime.now(UTC)


class CapabilityDescriptor(BaseModel):
    """A capability fact with an explicit execution scope and evidence source."""

    model_config = ConfigDict(extra="forbid")

    capability_id: str = Field(min_length=1, max_length=96)
    scope_type: CapabilityScope
    scope_id: str = Field(min_length=1, max_length=160)
    status: CapabilityStatus
    version: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    source: CapabilitySource
    last_checked_at: datetime = Field(default_factory=utc_now)
    last_smoke_at: datetime | None = None
    optional: bool = False
    required_for_platform: bool = False


class WorkerCapability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_name: str
    queue: str
    heartbeat: bool
    status: Literal["ready", "unavailable", "unknown"]
    capabilities: list[CapabilityDescriptor] = Field(default_factory=list)
    health: dict[str, Any] = Field(default_factory=dict)
    last_probe_at: datetime = Field(default_factory=utc_now)
    reason: str | None = None


class CapabilityDriftEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_id: str
    scope_type: CapabilityScope
    scope_id: str
    previous_status: CapabilityStatus
    current_status: CapabilityStatus
    detected_at: datetime = Field(default_factory=utc_now)


class CapabilitySnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checked_at: datetime = Field(default_factory=utc_now)
    capabilities: list[CapabilityDescriptor] = Field(default_factory=list)
    workers: list[WorkerCapability] = Field(default_factory=list)
    drift_events: list[CapabilityDriftEvent] = Field(default_factory=list)

    def find(
        self,
        capability_id: str,
        *,
        scope_type: CapabilityScope | None = None,
        scope_id: str | None = None,
    ) -> list[CapabilityDescriptor]:
        return [
            item
            for item in self.capabilities
            if item.capability_id == capability_id
            and (scope_type is None or item.scope_type == scope_type)
            and (scope_id is None or item.scope_id == scope_id)
        ]
