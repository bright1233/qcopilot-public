from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field
from sqlglot import exp, parse

from app.core.config import Settings, get_settings
from app.data_query.sql import SQLCandidate

_SYSTEM_SCHEMAS = {"pg_catalog", "information_schema", "pg_toast"}
_FORBIDDEN_LOCKS = re.compile(r"\bfor\s+(update|share|no\s+key\s+update)\b", re.IGNORECASE)
_ALLOWED_FUNCTIONS = {
    "count",
    "min",
    "max",
    "avg",
    "sum",
    "st_intersects",
    "st_within",
    "st_contains",
    "st_dwithin",
    "st_distance",
    "st_transform",
    "st_makeenvelope",
    "st_geomfromtext",
    "st_envelope",
    "st_asgeojson",
}

# A PostgreSQL statement can still mutate data while its top-level node is a
# SELECT: data-modifying CTEs such as ``WITH x AS (DELETE ... RETURNING ...)``
# are valid SQL.  The top-level SELECT check below is therefore insufficient;
# inspect the complete SQLGlot tree and reject every mutating/administrative
# statement node before applying the allow-lists.
_FORBIDDEN_STATEMENT_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Command,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.Grant,
    exp.Revoke,
    exp.Set,
    exp.Use,
)


class PermissionContext(BaseModel):
    user_id: str = "system"
    project_id: str
    allowed_data_sources: list[str] = Field(default_factory=list)
    allowed_tables: list[str] = Field(default_factory=list)
    allowed_layers: list[str] = Field(default_factory=list)
    allowed_columns: dict[str, list[str]] = Field(default_factory=dict)
    sensitive_data_access: bool = False


class GuardReport(BaseModel):
    statement_type: str
    referenced_tables: list[str] = Field(default_factory=list)
    referenced_columns: list[str] = Field(default_factory=list)
    referenced_functions: list[str] = Field(default_factory=list)
    limit: int | None = None
    warnings: list[str] = Field(default_factory=list)


class SQLGuardError(ValueError):
    pass


class SQLGuard:
    """AST, allowlist, table, column and limit guard for candidate SQL."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def validate(
        self,
        candidate: SQLCandidate,
        *,
        permission: PermissionContext,
        data_source_id: str,
        max_limit: int | None = None,
    ) -> GuardReport:
        if candidate.dialect != "postgres":
            raise SQLGuardError("only postgres SQL candidates are supported")
        if data_source_id not in permission.allowed_data_sources:
            raise SQLGuardError("data source is not allowed for this user")
        statements = parse(candidate.sql, read="postgres")
        if len(statements) != 1:
            raise SQLGuardError("multi-statement SQL is not allowed")
        statement = statements[0]
        if not isinstance(statement, exp.Select):
            raise SQLGuardError("only SELECT or WITH ... SELECT is allowed")
        if any(isinstance(node, _FORBIDDEN_STATEMENT_NODES) for node in statement.walk()):
            raise SQLGuardError("data-modifying or administrative statements are not allowed")
        if statement.args.get("locks") or _FORBIDDEN_LOCKS.search(candidate.sql):
            raise SQLGuardError("locking clauses are not allowed")

        tables, aliases, cte_names = self._tables(statement)
        self._guard_tables(tables, cte_names, permission)
        columns = self._guard_columns(statement, tables, aliases, cte_names, permission)
        functions = self._guard_functions(statement)
        limit = self._guard_limit(
            statement,
            candidate.params,
            max_limit or self.settings.data_query_max_limit,
        )
        return GuardReport(
            statement_type="SELECT",
            referenced_tables=sorted(tables),
            referenced_columns=sorted(columns),
            referenced_functions=sorted(functions),
            limit=limit,
        )

    @staticmethod
    def _tables(statement: exp.Expression) -> tuple[list[str], dict[str, str], set[str]]:
        cte_names = {cte.alias_or_name.lower() for cte in statement.find_all(exp.CTE)}
        tables: list[str] = []
        aliases: dict[str, str] = {}
        for table in statement.find_all(exp.Table):
            name = table.name
            if name.lower() in cte_names:
                continue
            schema = table.db
            full_name = f"{schema}.{name}" if schema else name
            tables.append(full_name)
            aliases[table.alias_or_name.lower()] = full_name
            aliases[name.lower()] = full_name
        return sorted(set(tables)), aliases, cte_names

    @staticmethod
    def _guard_tables(
        tables: list[str],
        cte_names: set[str],
        permission: PermissionContext,
    ) -> None:
        del cte_names
        allowed = set(permission.allowed_tables)
        for table in tables:
            schema, _, name = table.rpartition(".")
            if schema.lower() in _SYSTEM_SCHEMAS or name.lower() in _SYSTEM_SCHEMAS:
                raise SQLGuardError("system catalog access is not allowed")
            if table not in allowed and name not in allowed:
                raise SQLGuardError(f"table is not allowed: {table}")

    @staticmethod
    def _guard_columns(
        statement: exp.Expression,
        tables: list[str],
        aliases: dict[str, str],
        cte_names: set[str],
        permission: PermissionContext,
    ) -> set[str]:
        del cte_names
        columns: set[str] = set()
        all_allowed = set()
        for table in tables:
            all_allowed.update(
                permission.allowed_columns.get(
                    table,
                    permission.allowed_columns.get(table.rsplit(".", 1)[-1], []),
                )
            )
        for star in statement.find_all(exp.Star):
            if not isinstance(star.parent, exp.AggFunc):
                raise SQLGuardError("wildcard projection is not allowed")
        for column in statement.find_all(exp.Column):
            name = column.name
            if name == "*":
                continue
            qualifier = column.table.lower() if column.table else None
            table = aliases.get(qualifier or "") if qualifier else None
            allowed_columns = (
                permission.allowed_columns.get(table, [])
                if table
                else all_allowed
            )
            if name not in allowed_columns:
                raise SQLGuardError(f"column is not allowed: {name}")
            columns.add(name)
        return columns

    @staticmethod
    def _guard_functions(statement: exp.Expression) -> set[str]:
        functions: set[str] = set()
        for function in statement.walk():
            if isinstance(function, exp.Anonymous):
                name = function.name
            elif isinstance(function, exp.AggFunc):
                name = function.sql_name()
            else:
                continue
            normalized = name.lower()
            if normalized not in _ALLOWED_FUNCTIONS:
                raise SQLGuardError(f"function is not allowed: {name}")
            functions.add(normalized)
        return functions

    @staticmethod
    def _guard_limit(statement: exp.Select, params: dict[str, Any], max_limit: int) -> int | None:
        limit_expression = statement.args.get("limit")
        has_aggregate = any(isinstance(node, exp.AggFunc) for node in statement.walk())
        if limit_expression is None:
            if not has_aggregate:
                raise SQLGuardError("non-aggregate query must have a LIMIT")
            return None
        expression = limit_expression.expression
        if isinstance(expression, exp.Placeholder):
            value = params.get(expression.name)
        elif isinstance(expression, exp.Literal) and not expression.is_string:
            value = int(expression.this)
        else:
            raise SQLGuardError("LIMIT must be a numeric literal or bound parameter")
        if not isinstance(value, int) or value < 1 or value > max_limit:
            raise SQLGuardError(f"LIMIT must be between 1 and {max_limit}")
        return value
