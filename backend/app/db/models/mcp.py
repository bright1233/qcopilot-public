from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MCPServer(Base):
    __tablename__ = "mcp_servers"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    server_key: Mapped[str] = mapped_column(String(128), index=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    transport: Mapped[str] = mapped_column(String(32), default="streamable_http")
    endpoint: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # Kept for compatibility with the Stage 1/2 mock table contract.
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stdio_profile_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    scope_type: Mapped[str] = mapped_column(String(32), default="system")
    organization_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    owner_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    auth_type: Mapped[str] = mapped_column(String(32), default="none")
    credential_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="unknown", index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    trust_level: Mapped[str] = mapped_column(String(32), default="untrusted")
    risk_level: Mapped[str] = mapped_column(String(32), default="medium")
    connect_timeout_ms: Mapped[int] = mapped_column(Integer, default=10_000)
    request_timeout_ms: Mapped[int] = mapped_column(Integer, default=60_000)
    required_for_readiness: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("uq_mcp_servers_server_key", "server_key", unique=True),)


class MCPStdioProfile(Base):
    __tablename__ = "mcp_stdio_profiles"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    executable_ref: Mapped[str] = mapped_column(String(1024))
    args_template_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    working_directory_ref: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    environment_allowlist_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    network_policy_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    filesystem_policy_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MCPCapabilitySnapshot(Base):
    __tablename__ = "mcp_capability_snapshots"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    server_id: Mapped[str] = mapped_column(String(64), index=True)
    protocol_version: Mapped[str] = mapped_column(String(64), default="")
    server_info_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    server_capabilities_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_count: Mapped[int] = mapped_column(Integer, default=0)
    resource_count: Mapped[int] = mapped_column(Integer, default=0)
    prompt_count: Mapped[int] = mapped_column(Integer, default=0)
    fingerprint: Mapped[str] = mapped_column(String(128), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MCPTool(Base):
    __tablename__ = "mcp_tools"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    server_id: Mapped[str] = mapped_column(String(64), index=True)
    remote_name: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    input_schema_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    output_schema_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    remote_annotations_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    schema_fingerprint: Mapped[str] = mapped_column(String(128), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    review_status: Mapped[str] = mapped_column(String(32), default="pending_review", index=True)
    risk_level: Mapped[str] = mapped_column(String(32), default="medium")
    side_effect: Mapped[str] = mapped_column(String(32), default="unknown")
    idempotent: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_confirmation: Mapped[bool] = mapped_column(Boolean, default=True)
    workflow_compatible: Mapped[bool] = mapped_column(Boolean, default=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("uq_mcp_tools_server_remote_name", "server_id", "remote_name", unique=True),
    )


class MCPResource(Base):
    __tablename__ = "mcp_resources"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    server_id: Mapped[str] = mapped_column(String(64), index=True)
    uri: Mapped[str] = mapped_column(String(2048))
    name: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(128), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    permission_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("uq_mcp_resources_server_uri", "server_id", "uri", unique=True),)


class MCPPrompt(Base):
    __tablename__ = "mcp_prompts"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    server_id: Mapped[str] = mapped_column(String(64), index=True)
    remote_name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    arguments_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    fingerprint: Mapped[str] = mapped_column(String(128), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    auto_injection: Mapped[bool] = mapped_column(Boolean, default=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("uq_mcp_prompts_server_remote_name", "server_id", "remote_name", unique=True),
    )


class MCPToolBinding(Base):
    __tablename__ = "mcp_tool_bindings"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    mcp_tool_id: Mapped[str] = mapped_column(String(96), index=True)
    tool_registry_id: Mapped[str] = mapped_column(String(128), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    risk_level: Mapped[str] = mapped_column(String(32), default="medium")
    side_effect: Mapped[str] = mapped_column(String(32), default="unknown")
    idempotent: Mapped[bool] = mapped_column(Boolean, default=False)
    confirmation_policy: Mapped[str] = mapped_column(String(32), default="mandatory")
    permission_policy_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    workflow_compatible: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    schema_fingerprint: Mapped[str] = mapped_column(String(128), index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MCPPermission(Base):
    __tablename__ = "mcp_permissions"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    server_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    mcp_tool_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    subject_type: Mapped[str] = mapped_column(String(32))
    subject_id: Mapped[str] = mapped_column(String(128))
    scope_type: Mapped[str] = mapped_column(String(32), default="system")
    organization_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    actions_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MCPCredentialMetadata(Base):
    __tablename__ = "mcp_credentials_metadata"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    credential_ref: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    server_id: Mapped[str] = mapped_column(String(64), index=True)
    credential_owner: Mapped[str] = mapped_column(String(128))
    credential_type: Mapped[str] = mapped_column(String(32))
    organization_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MCPExecution(Base):
    __tablename__ = "mcp_executions"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    organization_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    server_id: Mapped[str] = mapped_column(String(64), index=True)
    mcp_tool_id: Mapped[str] = mapped_column(String(96), index=True)
    tool_registry_id: Mapped[str] = mapped_column(String(128), index=True)
    schema_fingerprint: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    confirmation_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    server_config_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    policy_snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    params_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    request_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    result_summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    artifact_ids_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MCPExecutionAttempt(Base):
    __tablename__ = "mcp_execution_attempts"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    execution_id: Mapped[str] = mapped_column(String(96), index=True)
    attempt: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="running")
    request_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifact_ids_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("uq_mcp_execution_attempt", "execution_id", "attempt", unique=True),)


class MCPEvent(Base):
    __tablename__ = "mcp_events"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    execution_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    server_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    mcp_tool_id: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    sequence: Mapped[int] = mapped_column(Integer, default=0)
    event_type: Mapped[str] = mapped_column(String(128), index=True)
    data_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_mcp_events_execution_sequence", "execution_id", "sequence", unique=True),
    )
