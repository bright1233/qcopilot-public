"""Provision the least-privilege Stage 4 query role and project RLS policies."""

from __future__ import annotations

import os
import re

from sqlalchemy import create_engine, text

SCHEMA = os.getenv("STAGE4_SCHEMA_NAME", "qcopilot_stage4")
ROLE = os.getenv("STAGE4_QUERY_ROLE", "qcopilot_query")
DATABASE_URL = os.getenv(
    "STAGE4_DATABASE_URL",
    "postgresql+psycopg://postgres@localhost:5432/postgres",
)
_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def quote(value: str) -> str:
    if not _SAFE_IDENTIFIER.fullmatch(value):
        raise ValueError(f"unsafe identifier: {value}")
    return f'"{value}"'


def provision() -> dict[str, object]:
    schema = quote(SCHEMA)
    role = quote(ROLE)
    tables = ["deposits", "faults", "geochem_samples", "admin_regions", "prediction_zones"]
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    with engine.begin() as connection:
        connection.execute(
            text(
                f"DO $$ BEGIN CREATE ROLE {role} NOLOGIN NOSUPERUSER NOCREATEDB "
                f"NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS; "
                "EXCEPTION WHEN duplicate_object THEN NULL; END $$;"
            )
        )
        connection.execute(text(f"GRANT USAGE ON SCHEMA {schema} TO {role}"))
        connection.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {role}"))
        for table_name in tables:
            table = f"{schema}.{quote(table_name)}"
            policy = quote(f"{ROLE}_{table_name}_project_scope")
            connection.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
            connection.execute(text(f"DROP POLICY IF EXISTS {policy} ON {table}"))
            connection.execute(
                text(
                    f"CREATE POLICY {policy} ON {table} FOR SELECT TO {role} "
                    "USING (project_id = current_setting('qcopilot.project_id', true))"
                )
            )
        connection.execute(
            text(
                f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} "
                f"GRANT SELECT ON TABLES TO {role}"
            )
        )
    return {"role": ROLE, "schema": SCHEMA, "tables": tables, "rls": True}


if __name__ == "__main__":
    print(provision())
