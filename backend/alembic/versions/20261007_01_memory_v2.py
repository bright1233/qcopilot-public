"""Add scoped memory, conversation summaries, candidates and audit rows."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op


revision: str = "20261007_01"
down_revision: str | None = "20260925_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_MEMORY_COLUMNS: tuple[tuple[str, sa.Column], ...] = (
    ("scope_type", sa.Column("scope_type", sa.String(32), nullable=False, server_default="user")),
    (
        "visibility",
        sa.Column("visibility", sa.String(32), nullable=False, server_default="private"),
    ),
    ("memory_key", sa.Column("memory_key", sa.String(160), nullable=True)),
    ("normalized_content", sa.Column("normalized_content", sa.Text(), nullable=True)),
    ("source_type", sa.Column("source_type", sa.String(64), nullable=True)),
    ("source_id", sa.Column("source_id", sa.String(128), nullable=True)),
    ("source_version", sa.Column("source_version", sa.String(128), nullable=True)),
    ("confidence_reason", sa.Column("confidence_reason", sa.String(500), nullable=True)),
    ("sensitivity", sa.Column("sensitivity", sa.String(32), nullable=False, server_default="normal")),
    ("expires_at", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True)),
    ("last_confirmed_at", sa.Column("last_confirmed_at", sa.DateTime(timezone=True), nullable=True)),
    ("supersedes_id", sa.Column("supersedes_id", sa.String(64), nullable=True)),
    ("dedupe_hash", sa.Column("dedupe_hash", sa.String(64), nullable=True)),
    (
        "policy_version",
        sa.Column("policy_version", sa.String(64), nullable=False, server_default="memory-policy-v1"),
    ),
    (
        "embedding_status",
        sa.Column("embedding_status", sa.String(32), nullable=False, server_default="disabled"),
    ),
    ("embedding_model", sa.Column("embedding_model", sa.String(128), nullable=True)),
    ("embedding_dimension", sa.Column("embedding_dimension", sa.Integer(), nullable=True)),
    ("embedding_json", sa.Column("embedding_json", sa.JSON(), nullable=True)),
    # Added as text first so SQLite/dev migrations remain runnable. PostgreSQL
    # is converted to vector(1024) below when the pgvector extension is present.
    ("embedding_v2", sa.Column("embedding_v2", sa.Text(), nullable=True)),
    ("metadata_json", sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'"))),
)


def _add_column_if_missing(bind: sa.Connection, table: str, name: str, column: sa.Column) -> None:
    inspector = sa.inspect(bind)
    if inspector.has_table(table):
        columns = {item["name"] for item in inspector.get_columns(table)}
        if name not in columns:
            op.add_column(table, column)


def _create_index_if_missing(bind: sa.Connection, name: str, table: str, columns: list[str]) -> None:
    inspector = sa.inspect(bind)
    if not inspector.has_table(table):
        return
    indexes = {item["name"] for item in inspector.get_indexes(table)}
    if name not in indexes:
        op.create_index(name, table, columns)


def upgrade() -> None:
    bind = op.get_bind()
    for name, column in _MEMORY_COLUMNS:
        _add_column_if_missing(bind, "memory_records", name, column)

    _create_index_if_missing(bind, "ix_memory_records_scope_type", "memory_records", ["scope_type"])
    _create_index_if_missing(bind, "ix_memory_records_visibility", "memory_records", ["visibility"])
    _create_index_if_missing(bind, "ix_memory_records_memory_key", "memory_records", ["memory_key"])
    _create_index_if_missing(bind, "ix_memory_records_source_id", "memory_records", ["source_id"])
    _create_index_if_missing(bind, "ix_memory_records_supersedes_id", "memory_records", ["supersedes_id"])
    _create_index_if_missing(bind, "ix_memory_records_dedupe_hash", "memory_records", ["dedupe_hash"])
    _create_index_if_missing(bind, "ix_memory_records_sensitivity", "memory_records", ["sensitivity"])
    _create_index_if_missing(bind, "ix_memory_records_embedding_status", "memory_records", ["embedding_status"])
    _create_index_if_missing(bind, "ix_memory_records_expiry", "memory_records", ["status", "expires_at"])
    if bind.dialect.name == "postgresql":
        column_types = {
            item["name"]: str(item["type"]).lower()
            for item in sa.inspect(bind).get_columns("memory_records")
        }
        if "vector" not in column_types.get("embedding_v2", ""):
            bind.execute(
                sa.text(
                    "ALTER TABLE memory_records ALTER COLUMN embedding_v2 "
                    "TYPE vector(1024) USING NULLIF(embedding_v2, '')::vector"
                )
            )
        if not any(
            item["name"] == "ix_memory_records_embedding_v2_hnsw"
            for item in sa.inspect(bind).get_indexes("memory_records")
        ):
            op.create_index(
                "ix_memory_records_embedding_v2_hnsw",
                "memory_records",
                ["embedding_v2"],
                postgresql_using="hnsw",
                postgresql_ops={"embedding_v2": "vector_cosine_ops"},
                postgresql_where=sa.text("embedding_v2 IS NOT NULL"),
            )
    _create_index_if_missing(
        bind,
        "ix_memory_records_scope_key",
        "memory_records",
        ["project_id", "scope_type", "memory_key", "status"],
    )
    if sa.inspect(bind).has_table("memory_records"):
        # Legacy rows are private to their existing owner.  They are never
        # promoted to project scope by a schema migration.
        bind.execute(
            sa.text(
                "UPDATE memory_records SET "
                "scope_type = COALESCE(scope_type, 'user'), "
                "visibility = COALESCE(visibility, 'private'), "
                "sensitivity = COALESCE(sensitivity, 'normal'), "
                "policy_version = COALESCE(policy_version, 'memory-policy-v1'), "
                "embedding_status = COALESCE(embedding_status, 'disabled'), "
                "normalized_content = COALESCE(normalized_content, lower(trim(content)))"
            )
        )
        if bind.dialect.name == "postgresql":
            constraints = {
                row["conname"]
                for row in bind.execute(
                    sa.text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid = 'memory_records'::regclass"
                    )
                ).mappings()
            }
            checks = {
                "ck_memory_records_scope_type": "scope_type IN ('user', 'project')",
                "ck_memory_records_scope_visibility": (
                    "(scope_type = 'user' AND visibility = 'private') OR "
                    "(scope_type = 'project' AND visibility = 'project')"
                ),
                "ck_memory_records_sensitivity": (
                    "sensitivity IN ('normal', 'personal', 'secret')"
                ),
            }
            for name, expression in checks.items():
                if name not in constraints:
                    bind.execute(
                        sa.text(
                            f"ALTER TABLE memory_records ADD CONSTRAINT {name} CHECK ({expression})"
                        )
                    )

    if not sa.inspect(bind).has_table("conversation_summaries"):
        op.create_table(
            "conversation_summaries",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("project_id", sa.String(64), nullable=False),
            sa.Column("conversation_id", sa.String(64), nullable=False),
            sa.Column("user_id", sa.String(64), nullable=True),
            sa.Column("summary", sa.Text(), nullable=False, server_default=""),
            sa.Column("covered_message_sequence", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(32), nullable=False, server_default="active"),
            sa.Column("source_message_ids_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("policy_version", sa.String(64), nullable=False, server_default="memory-policy-v1"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    _create_index_if_missing(bind, "ix_conversation_summaries_project_id", "conversation_summaries", ["project_id"])
    _create_index_if_missing(bind, "ix_conversation_summaries_conversation_id", "conversation_summaries", ["conversation_id"])
    _create_index_if_missing(bind, "ix_conversation_summaries_user_id", "conversation_summaries", ["user_id"])
    _create_index_if_missing(bind, "ix_conversation_summaries_status", "conversation_summaries", ["status"])
    _create_index_if_missing(
        bind,
        "ix_conversation_summaries_conversation_version",
        "conversation_summaries",
        ["conversation_id", "version"],
    )

    if not sa.inspect(bind).has_table("memory_candidates"):
        op.create_table(
            "memory_candidates",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("project_id", sa.String(64), nullable=False),
            sa.Column("conversation_id", sa.String(64), nullable=True),
            sa.Column("task_id", sa.String(64), nullable=True),
            sa.Column("user_id", sa.String(64), nullable=False),
            sa.Column("memory_key", sa.String(160), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("normalized_content", sa.Text(), nullable=False),
            sa.Column("suggested_scope", sa.String(32), nullable=False, server_default="user"),
            sa.Column("suggested_visibility", sa.String(32), nullable=False, server_default="private"),
            sa.Column("category", sa.String(32), nullable=False, server_default="fact"),
            sa.Column("evidence_refs_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("confidence", sa.Float(), nullable=True),
            sa.Column("confidence_reason", sa.String(500), nullable=True),
            sa.Column("sensitivity", sa.String(32), nullable=False, server_default="normal"),
            sa.Column("dedupe_hash", sa.String(64), nullable=False),
            sa.Column("extractor_version", sa.String(64), nullable=False, server_default="rules-v1"),
            sa.Column("prompt_version", sa.String(64), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("decision_reason", sa.String(500), nullable=True),
            sa.Column("reviewed_by", sa.String(64), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_memory_candidates_project_id", ["project_id"]),
        ("ix_memory_candidates_conversation_id", ["conversation_id"]),
        ("ix_memory_candidates_task_id", ["task_id"]),
        ("ix_memory_candidates_user_id", ["user_id"]),
        ("ix_memory_candidates_memory_key", ["memory_key"]),
        ("ix_memory_candidates_dedupe_hash", ["dedupe_hash"]),
        ("ix_memory_candidates_status", ["status"]),
        ("ix_memory_candidates_created_at", ["created_at"]),
        ("ix_memory_candidates_scope_status", ["project_id", "user_id", "status"]),
        ("ix_memory_candidates_dedupe_status", ["dedupe_hash", "status"]),
    ):
        _create_index_if_missing(bind, name, "memory_candidates", columns)
    if sa.inspect(bind).has_table("memory_candidates"):
        candidate_indexes = {
            item["name"] for item in sa.inspect(bind).get_indexes("memory_candidates")
        }
        if "uq_memory_candidates_active_dedupe" not in candidate_indexes:
            op.create_index(
                "uq_memory_candidates_active_dedupe",
                "memory_candidates",
                ["dedupe_hash"],
                unique=True,
                postgresql_where=sa.text("status IN ('pending', 'approved')"),
                sqlite_where=sa.text("status IN ('pending', 'approved')"),
            )

    if not sa.inspect(bind).has_table("memory_audit_events"):
        op.create_table(
            "memory_audit_events",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("memory_id", sa.String(64), nullable=True),
            sa.Column("candidate_id", sa.String(64), nullable=True),
            sa.Column("project_id", sa.String(64), nullable=False),
            sa.Column("user_id", sa.String(64), nullable=True),
            sa.Column("task_id", sa.String(64), nullable=True),
            sa.Column("conversation_id", sa.String(64), nullable=True),
            sa.Column("action", sa.String(64), nullable=False),
            sa.Column("decision", sa.String(32), nullable=False, server_default="allowed"),
            sa.Column("policy_version", sa.String(64), nullable=False, server_default="memory-policy-v1"),
            sa.Column("digest", sa.String(128), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name, columns in (
        ("ix_memory_audit_events_memory_id", ["memory_id"]),
        ("ix_memory_audit_events_candidate_id", ["candidate_id"]),
        ("ix_memory_audit_events_project_id", ["project_id"]),
        ("ix_memory_audit_events_user_id", ["user_id"]),
        ("ix_memory_audit_events_task_id", ["task_id"]),
        ("ix_memory_audit_events_conversation_id", ["conversation_id"]),
        ("ix_memory_audit_events_action", ["action"]),
        ("ix_memory_audit_events_created_at", ["created_at"]),
    ):
        _create_index_if_missing(bind, name, "memory_audit_events", columns)


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("memory_candidates"):
        candidate_indexes = {
            item["name"] for item in sa.inspect(bind).get_indexes("memory_candidates")
        }
        if "uq_memory_candidates_active_dedupe" in candidate_indexes:
            op.drop_index("uq_memory_candidates_active_dedupe", table_name="memory_candidates")
    for table in ("memory_audit_events", "memory_candidates", "conversation_summaries"):
        if sa.inspect(bind).has_table(table):
            op.drop_table(table)
    inspector = sa.inspect(bind)
    if not inspector.has_table("memory_records"):
        return
    indexes = {item["name"] for item in inspector.get_indexes("memory_records")}
    for name in (
        "ix_memory_records_embedding_v2_hnsw",
        "ix_memory_records_scope_key",
        "ix_memory_records_expiry",
        "ix_memory_records_embedding_status",
        "ix_memory_records_sensitivity",
        "ix_memory_records_dedupe_hash",
        "ix_memory_records_supersedes_id",
        "ix_memory_records_source_id",
        "ix_memory_records_memory_key",
        "ix_memory_records_visibility",
        "ix_memory_records_scope_type",
    ):
        if name in indexes:
            op.drop_index(name, table_name="memory_records")
    remaining = {item["name"] for item in sa.inspect(bind).get_columns("memory_records")}
    for name, _column in reversed(_MEMORY_COLUMNS):
        if name in remaining:
            op.drop_column("memory_records", name)
