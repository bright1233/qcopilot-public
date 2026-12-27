"""Persist non-secret user system preferences."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260819_03"
down_revision: str | None = "20260819_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("system_settings"):
        op.create_table(
            "system_settings",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("scope_type", sa.String(32), nullable=False, server_default="user"),
            sa.Column("scope_id", sa.String(128), nullable=False),
            sa.Column("key", sa.String(96), nullable=False),
            sa.Column("value_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("updated_by", sa.String(64), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.UniqueConstraint("scope_type", "scope_id", "key", name="uq_system_setting_scope_key"),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("system_settings")}
    if "ix_system_settings_scope_id" not in indexes:
        op.create_index("ix_system_settings_scope_id", "system_settings", ["scope_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("system_settings"):
        op.drop_table("system_settings")
