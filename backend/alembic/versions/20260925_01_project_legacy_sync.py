"""Keep legacy project identifiers compatible with the canonical project API.

Early deployments used ``projects.project_id/project_name`` as the primary
identifier.  Later migrations added canonical ``id/name`` columns while
retaining the legacy columns for foreign-key compatibility.  The ORM writes
only the canonical columns, so a legacy database otherwise rejects inserts
because the old columns are NOT NULL.  A small trigger keeps both pairs in
sync without widening the application role's DDL privileges.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260925_01"
down_revision: str | None = "20260918_05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_FUNCTION = "qcopilot_sync_project_legacy_columns"
_TRIGGER = "trg_projects_sync_legacy_columns"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("projects"):
        return
    columns = {item["name"] for item in inspector.get_columns("projects")}
    required = {"id", "name", "project_id", "project_name"}
    if not required.issubset(columns):
        return

    op.execute(
        sa.text(
            f"""
            CREATE OR REPLACE FUNCTION {_FUNCTION}()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF TG_OP = 'INSERT' THEN
                    NEW.id := COALESCE(NULLIF(NEW.id, ''), NEW.project_id);
                    NEW.project_id := COALESCE(NULLIF(NEW.project_id, ''), NEW.id);
                    NEW.name := COALESCE(NULLIF(NEW.name, ''), NEW.project_name);
                    NEW.project_name := COALESCE(NULLIF(NEW.project_name, ''), NEW.name);
                    RETURN NEW;
                END IF;

                -- Canonical writes are the normal application path.  If only
                -- the legacy value changed, preserve the old compatibility
                -- path instead of overwriting it with a stale canonical value.
                IF NEW.id IS DISTINCT FROM OLD.id
                   AND NEW.project_id IS NOT DISTINCT FROM OLD.project_id THEN
                    NEW.project_id := NEW.id;
                ELSIF NEW.project_id IS DISTINCT FROM OLD.project_id
                      AND NEW.id IS NOT DISTINCT FROM OLD.id THEN
                    NEW.id := NEW.project_id;
                END IF;

                IF NEW.name IS DISTINCT FROM OLD.name
                   AND NEW.project_name IS NOT DISTINCT FROM OLD.project_name THEN
                    NEW.project_name := NEW.name;
                ELSIF NEW.project_name IS DISTINCT FROM OLD.project_name
                      AND NEW.name IS NOT DISTINCT FROM OLD.name THEN
                    NEW.name := NEW.project_name;
                END IF;
                RETURN NEW;
            END;
            $$;
            """
        )
    )
    op.execute(sa.text(f"DROP TRIGGER IF EXISTS {_TRIGGER} ON projects"))
    op.execute(
        sa.text(
            f"""
            CREATE TRIGGER {_TRIGGER}
            BEFORE INSERT OR UPDATE OF project_id, project_name, id, name
            ON projects
            FOR EACH ROW
            EXECUTE FUNCTION {_FUNCTION}();
            """
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("projects"):
        return
    op.execute(sa.text(f"DROP TRIGGER IF EXISTS {_TRIGGER} ON projects"))
    op.execute(sa.text(f"DROP FUNCTION IF EXISTS {_FUNCTION}()"))
