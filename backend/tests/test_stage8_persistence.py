from app.db import models  # noqa: F401
from app.db.base import Base


def test_stage8_mcp_domain_tables_are_registered() -> None:
    expected = {
        "mcp_servers",
        "mcp_stdio_profiles",
        "mcp_capability_snapshots",
        "mcp_tools",
        "mcp_resources",
        "mcp_prompts",
        "mcp_tool_bindings",
        "mcp_permissions",
        "mcp_credentials_metadata",
        "mcp_executions",
        "mcp_events",
    }
    assert expected.issubset(Base.metadata.tables)


def test_mcp_servers_keep_legacy_address_column_for_compatibility() -> None:
    columns = Base.metadata.tables["mcp_servers"].columns
    assert "address" in columns
    assert {"server_key", "transport", "endpoint", "scope_type", "enabled"}.issubset(
        columns.keys()
    )


def test_mcp_execution_persists_frozen_policy_fields() -> None:
    columns = Base.metadata.tables["mcp_executions"].columns
    assert {
        "schema_fingerprint",
        "confirmation_id",
        "server_config_version",
        "policy_snapshot_json",
        "params_hash",
    }.issubset(columns.keys())
