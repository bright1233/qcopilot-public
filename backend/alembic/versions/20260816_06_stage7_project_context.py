"""Add the PostgreSQL project context tables required by Report Agent."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260816_06"
down_revision: str | None = "20260816_05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_if_missing(
    name: str,
    *columns: sa.Column,
    indexes: Sequence[tuple[str, str]] = (),
) -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(name):
        op.create_table(name, *columns)
    for index_name, column_name in indexes:
        if index_name not in {item["name"] for item in sa.inspect(bind).get_indexes(name)}:
            op.create_index(index_name, name, [column_name])


def _ensure_projects_table() -> None:
    """Create the project context table or adapt the legacy project table.

    Early local deployments created ``projects`` with ``project_id`` and
    ``project_name``.  Later domains use ``id`` and ``name`` as stable
    references.  Keep the legacy columns/foreign keys intact and add the
    canonical columns so new migrations can reference ``projects.id``.
    """

    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("projects"):
        op.create_table(
            "projects",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("status", sa.String(32), nullable=False, server_default="active"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        )
        return

    columns = {column["name"] for column in inspector.get_columns("projects")}
    legacy_id = "project_id" in columns
    if "id" not in columns and legacy_id:
        op.add_column("projects", sa.Column("id", sa.String(64), nullable=True))
        op.execute(sa.text("UPDATE projects SET id = project_id WHERE id IS NULL"))
        op.alter_column("projects", "id", nullable=False)
        existing_constraints = {
            constraint["name"]
            for constraint in sa.inspect(bind).get_unique_constraints("projects")
        }
        if "uq_projects_id" not in existing_constraints:
            op.create_unique_constraint("uq_projects_id", "projects", ["id"])

    columns = {column["name"] for column in sa.inspect(bind).get_columns("projects")}
    if "name" not in columns:
        op.add_column("projects", sa.Column("name", sa.String(255), nullable=True))
        source = "project_name" if "project_name" in columns else "id"
        op.execute(sa.text(f"UPDATE projects SET name = COALESCE({source}, id)"))
        op.alter_column("projects", "name", nullable=False)
    if "description" not in columns:
        op.add_column("projects", sa.Column("description", sa.Text(), nullable=False, server_default=""))
    if "updated_at" not in columns:
        op.add_column(
            "projects",
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.execute(sa.text("UPDATE projects SET updated_at = CURRENT_TIMESTAMP WHERE updated_at IS NULL"))
        op.alter_column("projects", "updated_at", nullable=False)
    if "metadata_json" not in columns:
        op.add_column(
            "projects",
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        )


def upgrade() -> None:
    _ensure_projects_table()
    _create_if_missing(
        "project_members",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("role", sa.String(64), nullable=False, server_default="member"),
        indexes=(("ix_project_members_project_id", "project_id"),),
    )
    _create_if_missing(
        "layers",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("layer_type", sa.String(32), nullable=False),
        sa.Column("visible", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        indexes=(("ix_layers_project_id", "project_id"),),
    )
    _create_if_missing(
        "data_assets",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("asset_type", sa.String(64), nullable=False),
        sa.Column("source", sa.String(255), nullable=False),
        sa.Column("project_id", sa.String(64)),
        sa.Column("status", sa.String(32), nullable=False, server_default="published"),
        indexes=(("ix_data_assets_project_id", "project_id"),),
    )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for name, index_name in (
        ("data_assets", "ix_data_assets_project_id"),
        ("layers", "ix_layers_project_id"),
        ("project_members", "ix_project_members_project_id"),
    ):
        if inspector.has_table(name) and index_name in {
            item["name"] for item in inspector.get_indexes(name)
        }:
            op.drop_index(index_name, table_name=name)
    for name in ("data_assets", "layers", "project_members", "projects"):
        if inspector.has_table(name):
            op.drop_table(name)
