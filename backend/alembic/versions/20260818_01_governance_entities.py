"""Persist frontend governance entities used by the real-data API."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260818_01"
down_revision: str | None = "20260817_06"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_column(table_name: str, column_name: str) -> bool:
    return column_name in {
        item["name"] for item in sa.inspect(op.get_bind()).get_columns(table_name)
    }


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("email", sa.String(255), nullable=False),
            sa.Column("role", sa.String(120), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="enabled"),
            sa.Column("last_login", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("email", name="uq_users_email"),
        )

    if not inspector.has_table("roles"):
        op.create_table(
            "roles",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column(
                "permissions_json",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("name", name="uq_roles_name"),
        )

    if inspector.has_table("data_assets"):
        if not _has_column("data_assets", "metadata_json"):
            op.add_column(
                "data_assets",
                sa.Column(
                    "metadata_json",
                    sa.JSON(),
                    nullable=False,
                    server_default=sa.text("'{}'"),
                ),
            )
        if not _has_column("data_assets", "updated_at"):
            op.add_column(
                "data_assets",
                sa.Column(
                    "updated_at",
                    sa.DateTime(timezone=True),
                    nullable=False,
                    server_default=sa.func.now(),
                ),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("data_assets"):
        if _has_column("data_assets", "updated_at"):
            op.drop_column("data_assets", "updated_at")
        if _has_column("data_assets", "metadata_json"):
            op.drop_column("data_assets", "metadata_json")
    if inspector.has_table("roles"):
        op.drop_table("roles")
    if inspector.has_table("users"):
        op.drop_table("users")
