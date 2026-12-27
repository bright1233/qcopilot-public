"""Add the durable algorithm catalog and release audit trail."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260912_01"
down_revision: str | None = "20260910_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "algorithms",
        sa.Column("id", sa.String(length=128), primary_key=True),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False, server_default="builtin"),
        sa.Column("owner_id", sa.String(length=64), nullable=False, server_default="system"),
        sa.Column("visibility", sa.String(length=32), nullable=False, server_default="public"),
        sa.Column("current_version", sa.String(length=32), nullable=False, server_default="v1"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_algorithms_category", "algorithms", ["category"])
    op.create_index("ix_algorithms_owner_id", "algorithms", ["owner_id"])
    op.create_index("ix_algorithms_visibility", "algorithms", ["visibility"])
    op.create_index("ix_algorithms_status", "algorithms", ["status"])

    op.create_table(
        "algorithm_versions",
        sa.Column("id", sa.String(length=160), primary_key=True),
        sa.Column("algorithm_id", sa.String(length=128), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("definition_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("handler", sa.String(length=255), nullable=False),
        sa.Column("schema_fingerprint", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("validation_status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("validation_result_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("runtime_requirements_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("published", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(length=64), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["algorithm_id"], ["algorithms.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("algorithm_id", "version", name="uq_algorithm_versions_algorithm_version"),
    )
    op.create_index("ix_algorithm_versions_algorithm_id", "algorithm_versions", ["algorithm_id"])
    op.create_index("ix_algorithm_versions_published", "algorithm_versions", ["published"])
    op.create_index("ix_algorithm_versions_enabled", "algorithm_versions", ["enabled"])

    op.create_table(
        "algorithm_audit_events",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("algorithm_id", sa.String(length=128), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=True),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=False, server_default="system"),
        sa.Column("detail_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_algorithm_audit_events_algorithm_id", "algorithm_audit_events", ["algorithm_id"])
    op.create_index("ix_algorithm_audit_events_action", "algorithm_audit_events", ["action"])


def downgrade() -> None:
    op.drop_index("ix_algorithm_audit_events_action", table_name="algorithm_audit_events")
    op.drop_index("ix_algorithm_audit_events_algorithm_id", table_name="algorithm_audit_events")
    op.drop_table("algorithm_audit_events")
    op.drop_index("ix_algorithm_versions_enabled", table_name="algorithm_versions")
    op.drop_index("ix_algorithm_versions_published", table_name="algorithm_versions")
    op.drop_index("ix_algorithm_versions_algorithm_id", table_name="algorithm_versions")
    op.drop_table("algorithm_versions")
    op.drop_index("ix_algorithms_status", table_name="algorithms")
    op.drop_index("ix_algorithms_visibility", table_name="algorithms")
    op.drop_index("ix_algorithms_owner_id", table_name="algorithms")
    op.drop_index("ix_algorithms_category", table_name="algorithms")
    op.drop_table("algorithms")
