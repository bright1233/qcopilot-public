"""Structured contracts for scoped Agent memory.

Memory is deliberately represented as data with provenance.  These models are
used at the Graph/Handoff boundary so a downstream Agent cannot receive an
arbitrary database object or silently widen the memory scope.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MemoryScopeType = Literal["user", "project", "organization"]
MemoryVisibility = Literal["private", "project", "organization"]
MemorySensitivity = Literal["normal", "personal", "secret"]
MemoryCandidateStatus = Literal["pending", "approved", "rejected", "blocked"]
MemoryDecisionType = Literal["approve", "reject", "correct", "forget"]


class MemoryReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    memory_id: str = Field(min_length=1, max_length=64)
    memory_key: str | None = Field(default=None, max_length=160)
    scope_type: MemoryScopeType = "user"
    project_id: str = Field(min_length=1, max_length=64)
    version: int = Field(default=1, ge=1)
    source_refs: list[str] = Field(default_factory=list, max_length=50)
    confidence: float | None = Field(default=None, ge=0, le=1)
    sensitivity: MemorySensitivity = "normal"
    digest: str = Field(min_length=8, max_length=128)


class MemoryContextItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reference: MemoryReference
    content: str = Field(min_length=1, max_length=4_000)
    category: str = Field(min_length=1, max_length=32)
    trust: Literal["user_confirmed", "project_confirmed", "evidence_backed", "unconfirmed"]
    match_method: Literal["snapshot", "keyword", "vector", "hybrid"] = "snapshot"
    source_refs: list[str] = Field(default_factory=list, max_length=50)


class MemoryContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_version: str = Field(default="memory-policy-v1", max_length=64)
    snapshot_id: str = Field(min_length=1, max_length=96)
    items: list[MemoryContextItem] = Field(default_factory=list, max_length=50)
    total_items: int = Field(default=0, ge=0)
    truncated_items: int = Field(default=0, ge=0)
    input_tokens_estimate: int = Field(default=0, ge=0)
    digest: str = Field(min_length=8, max_length=128)
    status: Literal["ready", "disabled", "degraded", "denied"] = "ready"
    reason: str | None = Field(default=None, max_length=160)


class MemoryCandidateContract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(min_length=1, max_length=64)
    project_id: str = Field(min_length=1, max_length=64)
    user_id: str = Field(min_length=1, max_length=64)
    conversation_id: str | None = Field(default=None, max_length=64)
    task_id: str | None = Field(default=None, max_length=64)
    memory_key: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=20_000)
    suggested_scope: MemoryScopeType = "user"
    suggested_visibility: MemoryVisibility = "private"
    category: str = Field(default="fact", min_length=1, max_length=32)
    evidence_refs: list[str] = Field(default_factory=list, max_length=50)
    confidence: float | None = Field(default=None, ge=0, le=1)
    sensitivity: MemorySensitivity = "normal"
    extractor_version: str = Field(default="rules-v1", max_length=64)
    status: MemoryCandidateStatus = "pending"
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: MemoryDecisionType
    comment: str | None = Field(default=None, max_length=500)
    scope_type: MemoryScopeType | None = None
    visibility: MemoryVisibility | None = None


class MemoryPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str = "memory-policy-v1"
    max_items: int = Field(default=12, ge=1, le=50)
    max_tokens: int = Field(default=4_000, ge=128, le=32_000)
    max_chars_per_item: int = Field(default=1_200, ge=128, le=8_000)
    allow_personal: bool = False
    allow_organization: bool = False
    include_unconfirmed: bool = False


__all__ = [
    "MemoryCandidateContract",
    "MemoryContext",
    "MemoryContextItem",
    "MemoryDecision",
    "MemoryDecisionType",
    "MemoryPolicy",
    "MemoryReference",
    "MemoryScopeType",
    "MemorySensitivity",
    "MemoryVisibility",
]
