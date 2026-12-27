from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MCPTransport = Literal["streamable_http", "stdio", "sse"]
MCPScope = Literal["system", "organization", "project", "personal"]
MCPAuthType = Literal["none", "bearer", "api_key_header", "oauth2"]
MCPTrustLevel = Literal["untrusted", "reviewed", "trusted"]
MCPRiskLevel = Literal["low", "medium", "high", "critical"]
MCPServerStatus = Literal[
    "draft",
    "unknown",
    "healthy",
    "degraded",
    "unreachable",
    "auth_required",
    "auth_failed",
    "schema_changed",
    "disabled",
]


class MCPServerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server_key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,127}$")
    name: str = Field(min_length=1, max_length=255)
    description: str = ""
    transport: MCPTransport = "streamable_http"
    endpoint: str | None = None
    stdio_profile_id: str | None = None
    scope_type: MCPScope = "system"
    organization_id: str | None = None
    project_id: str | None = None
    owner_user_id: str | None = None
    auth_type: MCPAuthType = "none"
    credential_ref: str | None = None
    trust_level: MCPTrustLevel = "untrusted"
    risk_level: MCPRiskLevel = "medium"
    connect_timeout_ms: int = Field(default=10_000, ge=100, le=120_000)
    request_timeout_ms: int = Field(default=60_000, ge=100, le=900_000)
    required_for_readiness: bool = False

    @model_validator(mode="after")
    def validate_transport_config(self) -> MCPServerCreate:
        if self.transport == "streamable_http" and not self.endpoint:
            raise ValueError("streamable_http server requires endpoint")
        if self.transport == "stdio" and not self.stdio_profile_id:
            raise ValueError("stdio server requires approved stdio_profile_id")
        if self.transport == "sse":
            raise ValueError("SSE compatibility transport is disabled for new servers")
        if self.scope_type == "organization" and not self.organization_id:
            raise ValueError("organization scope requires organization_id")
        if self.scope_type == "project" and not self.project_id:
            raise ValueError("project scope requires project_id")
        if self.scope_type == "personal" and not self.owner_user_id:
            raise ValueError("personal scope requires owner_user_id")
        if self.auth_type != "none" and not self.credential_ref:
            raise ValueError("authenticated server requires credential_ref")
        return self


class MCPServerPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    endpoint: str | None = None
    credential_ref: str | None = None
    trust_level: MCPTrustLevel | None = None
    risk_level: MCPRiskLevel | None = None
    connect_timeout_ms: int | None = Field(default=None, ge=100, le=120_000)
    request_timeout_ms: int | None = Field(default=None, ge=100, le=900_000)
    required_for_readiness: bool | None = None
    enabled: bool | None = None


class MCPServerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    server_key: str
    name: str
    description: str
    transport: MCPTransport
    endpoint: str | None
    stdio_profile_id: str | None
    scope_type: MCPScope
    organization_id: str | None
    project_id: str | None
    owner_user_id: str | None
    auth_type: MCPAuthType
    credential_ref: str | None
    status: MCPServerStatus
    enabled: bool
    trust_level: MCPTrustLevel
    risk_level: MCPRiskLevel
    required_for_readiness: bool
    created_by: str
    created_at: datetime | None
    updated_at: datetime | None


class MCPToolPolicyPatch(BaseModel):
    risk_level: MCPRiskLevel
    side_effect: Literal["none", "read", "write", "external", "unknown"]
    idempotent: bool
    requires_confirmation: bool = True
    workflow_compatible: bool = False
    permission_policy: dict[str, Any] = Field(default_factory=dict)


class MCPPermissionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    actions: list[str] | None = Field(default=None, max_length=32)


class MCPPermissionRead(BaseModel):
    id: str
    server_id: str | None = None
    mcp_tool_id: str | None = None
    server_name: str | None = None
    tool_name: str | None = None
    subject_type: str
    subject_id: str
    scope_type: str
    organization_id: str | None = None
    project_id: str | None = None
    actions: list[str] = Field(default_factory=list)
    enabled: bool
    risk_level: str | None = None
    review_status: str | None = None
    schema_fingerprint: str | None = None
    expires_at: datetime | None = None
    updated_at: datetime | None = None


class MCPToolRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    server_id: str
    remote_name: str
    display_name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    remote_annotations: dict[str, Any]
    schema_fingerprint: str
    enabled: bool
    review_status: str
    risk_level: str
    side_effect: str
    idempotent: bool
    requires_confirmation: bool
    workflow_compatible: bool
    last_seen_at: datetime | None


class MCPConnectionTestResult(BaseModel):
    status: str
    reachable: bool
    protocol_version: str | None = None
    server_info: dict[str, Any] = Field(default_factory=dict)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int | None = None
    error_code: str | None = None
    error_message: str | None = None
