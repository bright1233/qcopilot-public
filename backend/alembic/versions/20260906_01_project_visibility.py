"""Give ordinary users a safe default read scope for project data.

The migration keeps project membership as the write boundary.  Ordinary users
can therefore discover the existing public project catalog after login while
project owners and editors remain responsible for mutations.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260906_01"
down_revision: str | None = "20260905_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DEFAULT_READ_PERMISSIONS = [
    "projects.read.all",
    "data.read",
    "layers.read",
    "knowledge.read",
    "memory.read",
    "workflow.read",
    "report.read",
    "agent.trace.read",
    "copilot.use",
    "mcp.resource.read",
]


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("roles"):
        return

    metadata = sa.MetaData()
    roles = sa.Table("roles", metadata, autoload_with=bind)
    users = (
        sa.Table("users", metadata, autoload_with=bind)
        if inspector.has_table("users")
        else None
    )
    role_row = bind.execute(
        sa.select(roles.c.id).where(roles.c.name == "普通用户")
    ).first()
    role_id = str(role_row[0]) if role_row else "role_user"
    if role_row is None:
        bind.execute(
            sa.insert(roles).values(
                id=role_id,
                name="普通用户",
                description="可查看公共项目数据和运行结果的只读用户",
                permissions_json=DEFAULT_READ_PERMISSIONS,
                created_at=sa.func.now(),
                updated_at=sa.func.now(),
            )
        )
    else:
        bind.execute(
            sa.update(roles)
            .where(roles.c.id == role_id)
            .values(
                permissions_json=DEFAULT_READ_PERMISSIONS,
                updated_at=sa.func.now(),
            )
        )

    if users is not None:
        bind.execute(
            sa.update(users)
            .where(users.c.role.in_(["普通用户", "user", "role_user", "viewer", "只读用户"]))
            .values(role=role_id)
        )


def downgrade() -> None:
    # Permission backfills are intentionally not reversed automatically: doing
    # so could remove explicit access granted after this migration ran.
    pass
