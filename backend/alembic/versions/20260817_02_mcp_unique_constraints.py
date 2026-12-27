"""Stage 8 MCP stable registry identity constraints."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260817_02"
down_revision: str | None = "20260817_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    existing = {item["name"] for item in sa.inspect(bind).get_indexes("mcp_servers")}
    if "uq_mcp_servers_server_key" not in existing:
        op.create_index("uq_mcp_servers_server_key", "mcp_servers", ["server_key"], unique=True)
    for name, table, columns in (
        ("uq_mcp_tools_server_remote_name", "mcp_tools", ["server_id", "remote_name"]),
        ("uq_mcp_resources_server_uri", "mcp_resources", ["server_id", "uri"]),
        ("uq_mcp_prompts_server_remote_name", "mcp_prompts", ["server_id", "remote_name"]),
    ):
        if name not in {item["name"] for item in sa.inspect(bind).get_indexes(table)}:
            op.create_index(name, table, columns, unique=True)


def downgrade() -> None:
    op.drop_index("uq_mcp_prompts_server_remote_name", table_name="mcp_prompts")
    op.drop_index("uq_mcp_resources_server_uri", table_name="mcp_resources")
    op.drop_index("uq_mcp_tools_server_remote_name", table_name="mcp_tools")
    op.drop_index("uq_mcp_servers_server_key", table_name="mcp_servers")
