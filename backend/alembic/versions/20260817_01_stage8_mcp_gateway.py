"""Stage 8 MCP Gateway persistence.

The original ``mcp_servers`` table was a Stage 1 mock contract.  This
migration extends it in place and adds the durable MCP domain tables required
for discovery, review, mapping, execution, audit and recovery.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260817_01"
down_revision: str | None = "20260816_06"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json(value: str) -> sa.TextClause:
    return sa.text(f"'{value}'")


def _indexes(bind, table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(bind).get_indexes(table)}


def _index(bind, name: str, table: str, columns: list[str], *, unique: bool = False) -> None:
    if name not in _indexes(bind, table):
        op.create_index(name, table, columns, unique=unique)


def _ensure_columns(bind, table: str, columns: dict[str, sa.Column]) -> None:
    existing = {item["name"] for item in sa.inspect(bind).get_columns(table)}
    for name, column in columns.items():
        if name not in existing:
            op.add_column(table, column)


def _create_server_table(bind) -> None:
    if not sa.inspect(bind).has_table("mcp_servers"):
        op.create_table(
            "mcp_servers",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("server_key", sa.String(128), nullable=False),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("transport", sa.String(32), nullable=False, server_default="streamable_http"),
            sa.Column("endpoint", sa.String(1024), nullable=True),
            sa.Column("address", sa.String(500), nullable=True),
            sa.Column("stdio_profile_id", sa.String(64), nullable=True),
            sa.Column("scope_type", sa.String(32), nullable=False, server_default="system"),
            sa.Column("organization_id", sa.String(64), nullable=True),
            sa.Column("project_id", sa.String(64), nullable=True),
            sa.Column("owner_user_id", sa.String(64), nullable=True),
            sa.Column("auth_type", sa.String(32), nullable=False, server_default="none"),
            sa.Column("credential_ref", sa.String(255), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="unknown"),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("trust_level", sa.String(32), nullable=False, server_default="untrusted"),
            sa.Column("risk_level", sa.String(32), nullable=False, server_default="medium"),
            sa.Column("connect_timeout_ms", sa.Integer(), nullable=False, server_default="10000"),
            sa.Column("request_timeout_ms", sa.Integer(), nullable=False, server_default="60000"),
            sa.Column("required_for_readiness", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
        return

    _ensure_columns(
        bind,
        "mcp_servers",
        {
            "server_key": sa.Column("server_key", sa.String(128), nullable=True),
            "description": sa.Column("description", sa.Text(), nullable=False, server_default=""),
            "transport": sa.Column("transport", sa.String(32), nullable=False, server_default="streamable_http"),
            "endpoint": sa.Column("endpoint", sa.String(1024), nullable=True),
            "stdio_profile_id": sa.Column("stdio_profile_id", sa.String(64), nullable=True),
            "scope_type": sa.Column("scope_type", sa.String(32), nullable=False, server_default="system"),
            "organization_id": sa.Column("organization_id", sa.String(64), nullable=True),
            "project_id": sa.Column("project_id", sa.String(64), nullable=True),
            "owner_user_id": sa.Column("owner_user_id", sa.String(64), nullable=True),
            "auth_type": sa.Column("auth_type", sa.String(32), nullable=False, server_default="none"),
            "credential_ref": sa.Column("credential_ref", sa.String(255), nullable=True),
            "enabled": sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            "trust_level": sa.Column("trust_level", sa.String(32), nullable=False, server_default="untrusted"),
            "risk_level": sa.Column("risk_level", sa.String(32), nullable=False, server_default="medium"),
            "connect_timeout_ms": sa.Column("connect_timeout_ms", sa.Integer(), nullable=False, server_default="10000"),
            "request_timeout_ms": sa.Column("request_timeout_ms", sa.Integer(), nullable=False, server_default="60000"),
            "required_for_readiness": sa.Column("required_for_readiness", sa.Boolean(), nullable=False, server_default=sa.false()),
            "created_by": sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            "created_at": sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            "updated_at": sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        },
    )
    op.execute(
        sa.text(
            "UPDATE mcp_servers SET server_key = lower(regexp_replace(id, '[^a-zA-Z0-9_]+', '_', 'g')) "
            "WHERE server_key IS NULL"
        )
    )
    op.execute(sa.text("UPDATE mcp_servers SET endpoint = address WHERE endpoint IS NULL"))


def _create_tables(bind) -> None:
    if not sa.inspect(bind).has_table("mcp_stdio_profiles"):
        op.create_table(
            "mcp_stdio_profiles",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("executable_ref", sa.String(1024), nullable=False),
            sa.Column("args_template_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("working_directory_ref", sa.String(1024), nullable=True),
            sa.Column("environment_allowlist_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("network_policy_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("filesystem_policy_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )

    table_specs: dict[str, list[sa.Column]] = {
        "mcp_capability_snapshots": [
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("server_id", sa.String(64), nullable=False),
            sa.Column("protocol_version", sa.String(64), nullable=False, server_default=""),
            sa.Column("server_info_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("server_capabilities_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("instructions", sa.Text(), nullable=True),
            sa.Column("tool_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("resource_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("prompt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("fingerprint", sa.String(128), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        ],
        "mcp_tools": [
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("server_id", sa.String(64), nullable=False),
            sa.Column("remote_name", sa.String(255), nullable=False),
            sa.Column("display_name", sa.String(255), nullable=False, server_default=""),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("input_schema_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("output_schema_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("remote_annotations_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("schema_fingerprint", sa.String(128), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("review_status", sa.String(32), nullable=False, server_default="pending_review"),
            sa.Column("risk_level", sa.String(32), nullable=False, server_default="medium"),
            sa.Column("side_effect", sa.String(32), nullable=False, server_default="unknown"),
            sa.Column("idempotent", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("requires_confirmation", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("workflow_compatible", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        ],
        "mcp_resources": [
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("server_id", sa.String(64), nullable=False),
            sa.Column("uri", sa.String(2048), nullable=False),
            sa.Column("name", sa.String(255), nullable=False, server_default=""),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("mime_type", sa.String(128), nullable=True),
            sa.Column("fingerprint", sa.String(128), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("permission_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        ],
        "mcp_prompts": [
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("server_id", sa.String(64), nullable=False),
            sa.Column("remote_name", sa.String(255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("arguments_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("fingerprint", sa.String(128), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("auto_injection", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        ],
        "mcp_tool_bindings": [
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mcp_tool_id", sa.String(96), nullable=False),
            sa.Column("tool_registry_id", sa.String(128), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("risk_level", sa.String(32), nullable=False, server_default="medium"),
            sa.Column("side_effect", sa.String(32), nullable=False, server_default="unknown"),
            sa.Column("idempotent", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("confirmation_policy", sa.String(32), nullable=False, server_default="mandatory"),
            sa.Column("permission_policy_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("workflow_compatible", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("approved_by", sa.String(64), nullable=True),
            sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("schema_fingerprint", sa.String(128), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        ],
        "mcp_permissions": [
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("server_id", sa.String(64), nullable=True),
            sa.Column("mcp_tool_id", sa.String(96), nullable=True),
            sa.Column("subject_type", sa.String(32), nullable=False),
            sa.Column("subject_id", sa.String(128), nullable=False),
            sa.Column("scope_type", sa.String(32), nullable=False, server_default="system"),
            sa.Column("organization_id", sa.String(64), nullable=True),
            sa.Column("project_id", sa.String(64), nullable=True),
            sa.Column("actions_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        ],
        "mcp_credentials_metadata": [
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("credential_ref", sa.String(255), nullable=False),
            sa.Column("server_id", sa.String(64), nullable=False),
            sa.Column("credential_owner", sa.String(128), nullable=False),
            sa.Column("credential_type", sa.String(32), nullable=False),
            sa.Column("organization_id", sa.String(64), nullable=True),
            sa.Column("project_id", sa.String(64), nullable=True),
            sa.Column("user_id", sa.String(64), nullable=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("revoked", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        ],
        "mcp_executions": [
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("task_id", sa.String(64), nullable=True),
            sa.Column("conversation_id", sa.String(64), nullable=True),
            sa.Column("user_id", sa.String(64), nullable=True),
            sa.Column("organization_id", sa.String(64), nullable=True),
            sa.Column("project_id", sa.String(64), nullable=True),
            sa.Column("server_id", sa.String(64), nullable=False),
            sa.Column("mcp_tool_id", sa.String(96), nullable=False),
            sa.Column("tool_registry_id", sa.String(128), nullable=False),
            sa.Column("schema_fingerprint", sa.String(128), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("confirmation_id", sa.String(96), nullable=True),
            sa.Column("server_config_version", sa.String(128), nullable=True),
            sa.Column("policy_snapshot_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("params_hash", sa.String(128), nullable=True),
            sa.Column("request_summary_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("result_summary_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("artifact_ids_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("error_code", sa.String(128), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("duration_ms", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        ],
        "mcp_events": [
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("execution_id", sa.String(96), nullable=True),
            sa.Column("server_id", sa.String(64), nullable=True),
            sa.Column("mcp_tool_id", sa.String(96), nullable=True),
            sa.Column("task_id", sa.String(64), nullable=True),
            sa.Column("sequence", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("event_type", sa.String(128), nullable=False),
            sa.Column("data_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        ],
    }
    inspector = sa.inspect(bind)
    for name, columns in table_specs.items():
        if not inspector.has_table(name):
            op.create_table(name, *columns)
        inspector = sa.inspect(bind)


def upgrade() -> None:
    bind = op.get_bind()
    _create_server_table(bind)
    _create_tables(bind)

    for name, columns in {
        "ix_mcp_servers_server_key": ("mcp_servers", ["server_key"]),
        "ix_mcp_servers_status": ("mcp_servers", ["status"]),
        "ix_mcp_servers_organization_id": ("mcp_servers", ["organization_id"]),
        "ix_mcp_servers_project_id": ("mcp_servers", ["project_id"]),
        "ix_mcp_servers_owner_user_id": ("mcp_servers", ["owner_user_id"]),
        "ix_mcp_capability_snapshots_server_id": ("mcp_capability_snapshots", ["server_id"]),
        "ix_mcp_capability_snapshots_fingerprint": ("mcp_capability_snapshots", ["fingerprint"]),
        "ix_mcp_tools_server_id": ("mcp_tools", ["server_id"]),
        "ix_mcp_tools_review_status": ("mcp_tools", ["review_status"]),
        "ix_mcp_tools_schema_fingerprint": ("mcp_tools", ["schema_fingerprint"]),
        "ix_mcp_resources_server_id": ("mcp_resources", ["server_id"]),
        "ix_mcp_resources_fingerprint": ("mcp_resources", ["fingerprint"]),
        "ix_mcp_prompts_server_id": ("mcp_prompts", ["server_id"]),
        "ix_mcp_prompts_fingerprint": ("mcp_prompts", ["fingerprint"]),
        "ix_mcp_tool_bindings_mcp_tool_id": ("mcp_tool_bindings", ["mcp_tool_id"]),
        "ix_mcp_tool_bindings_tool_registry_id": ("mcp_tool_bindings", ["tool_registry_id"]),
        "ix_mcp_tool_bindings_schema_fingerprint": ("mcp_tool_bindings", ["schema_fingerprint"]),
        "ix_mcp_permissions_server_id": ("mcp_permissions", ["server_id"]),
        "ix_mcp_permissions_mcp_tool_id": ("mcp_permissions", ["mcp_tool_id"]),
        "ix_mcp_permissions_project_id": ("mcp_permissions", ["project_id"]),
        "ix_mcp_credentials_metadata_credential_ref": ("mcp_credentials_metadata", ["credential_ref"]),
        "ix_mcp_credentials_metadata_server_id": ("mcp_credentials_metadata", ["server_id"]),
        "ix_mcp_credentials_metadata_project_id": ("mcp_credentials_metadata", ["project_id"]),
        "ix_mcp_executions_task_id": ("mcp_executions", ["task_id"]),
        "ix_mcp_executions_server_id": ("mcp_executions", ["server_id"]),
        "ix_mcp_executions_mcp_tool_id": ("mcp_executions", ["mcp_tool_id"]),
        "ix_mcp_executions_project_id": ("mcp_executions", ["project_id"]),
        "ix_mcp_executions_status": ("mcp_executions", ["status"]),
        "ix_mcp_events_execution_id": ("mcp_events", ["execution_id"]),
        "ix_mcp_events_event_type": ("mcp_events", ["event_type"]),
        "ix_mcp_events_task_id": ("mcp_events", ["task_id"]),
    }.items():
        _index(bind, name, columns[0], columns[1])
    _index(bind, "uq_mcp_servers_server_key", "mcp_servers", ["server_key"], unique=True)
    _index(bind, "uq_mcp_credentials_metadata_credential_ref", "mcp_credentials_metadata", ["credential_ref"], unique=True)
    _index(bind, "uq_mcp_events_execution_sequence", "mcp_events", ["execution_id", "sequence"], unique=True)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in (
        "mcp_events",
        "mcp_executions",
        "mcp_credentials_metadata",
        "mcp_permissions",
        "mcp_tool_bindings",
        "mcp_prompts",
        "mcp_resources",
        "mcp_tools",
        "mcp_capability_snapshots",
        "mcp_stdio_profiles",
    ):
        if inspector.has_table(table):
            op.drop_table(table)
