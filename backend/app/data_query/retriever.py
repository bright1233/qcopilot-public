from __future__ import annotations

from collections import defaultdict
from typing import Any

from pydantic import BaseModel, Field

from app.data_query.catalog import COLUMN_ALIASES, TABLE_ALIASES, SchemaRegistry
from app.data_query.domain_catalog import CompanyDictionary, parse_company_dictionary
from app.data_query.intent import QueryIntent


class RetrievedColumn(BaseModel):
    column: str
    data_type: str
    nullable: bool
    primary_key: bool
    semantic_aliases: list[str] = Field(default_factory=list)
    unit: str | None = None
    queryable: bool
    sensitive: bool
    geometry_column: str | None = None
    geometry_type: str | None = None
    srid: int | None = None
    coordinate_dimension: int | None = None
    spatial_index: bool = False


class RetrievedTable(BaseModel):
    schema_name: str
    table: str
    aliases: list[str] = Field(default_factory=list)
    score: float = 0
    feature_count_estimate: int | None = None
    extent: list[float] | None = None
    columns: list[RetrievedColumn] = Field(default_factory=list)


class RetrievedSchema(BaseModel):
    data_source_id: str
    tables: list[RetrievedTable] = Field(default_factory=list)
    matched_terms: list[str] = Field(default_factory=list)


class SchemaRetriever:
    """Retrieve only schema metadata relevant to one structured intent."""

    def __init__(
        self,
        registry: SchemaRegistry | None = None,
        domain_dictionary: CompanyDictionary | None = None,
    ) -> None:
        self.registry = registry or SchemaRegistry()
        self.domain_dictionary = domain_dictionary or self._load_domain_dictionary()

    @staticmethod
    def _load_domain_dictionary() -> CompanyDictionary:
        from pathlib import Path

        source = Path(__file__).resolve().parents[3] / "data" / "找矿字典带类型.md"
        if not source.exists():
            return CompanyDictionary(str(source), "unavailable", [])
        return parse_company_dictionary(source)

    def retrieve(
        self,
        intent: QueryIntent,
        data_source_id: str,
        *,
        include_sensitive: bool = False,
    ) -> RetrievedSchema:
        """Retrieve schema rows visible to the caller's data permissions.

        Sensitivity is applied before the resolved context is handed to the
        planner.  A later SQL guard remains mandatory, but hiding unauthorized
        columns here prevents them from entering prompts, plan previews, or
        generated explanations in the first place.
        """

        entries = self.registry.list_entries(data_source_id)
        grouped: dict[tuple[str, str], list[Any]] = defaultdict(list)
        for entry in entries:
            grouped[(entry.schema_name, entry.table_name)].append(entry)

        requested = {value.lower() for value in intent.requested_fields}
        requested.update(filter_item.field_hint.lower() for filter_item in intent.filters)
        requested.update(value.lower() for value in intent.group_by)
        requested.update(value.field_hint.lower() for value in intent.order_by)
        entity_hints = {
            value.lower() for value in intent.target_entities + intent.target_layer_hints
        }
        matched_terms: list[str] = []
        tables: list[RetrievedTable] = []

        for (schema_name, table_name), rows in grouped.items():
            domain_table = next(
                (
                    item
                    for item in self.domain_dictionary.tables
                    if item.physical_table.lower() == table_name.lower()
                ),
                None,
            )
            aliases = list(TABLE_ALIASES.get(table_name, []))
            if domain_table:
                aliases.extend(
                    [
                        domain_table.name,
                        *domain_table.data_types,
                        *domain_table.semantics,
                        *domain_table.user_questions,
                    ]
                )
            score = self._table_score(table_name, aliases, entity_hints)
            column_scores: dict[str, float] = {}
            for row in rows:
                domain_field = next(
                    (
                        item
                        for item in (domain_table.fields if domain_table else [])
                        if item.physical_field.lower() == row.column_name.lower()
                    ),
                    None,
                )
                column_score = self._column_score(
                    table_name,
                    row.column_name,
                    [
                        *(row.semantic_aliases_json or []),
                        *(domain_field.aliases if domain_field else []),
                        *(
                            [domain_field.name, domain_field.semantic]
                            if domain_field
                            else []
                        ),
                    ],
                    requested,
                )
                if column_score:
                    score += column_score
                    column_scores[row.column_name] = column_score
            if intent.query_type == "metadata":
                score = max(score, 1)
            if score > 0 and intent.spatial_relation and any(row.geometry_column for row in rows):
                score += 2
            if score <= 0:
                continue

            geometry_row = next((row for row in rows if row.geometry_column), None)
            selected_rows = self._select_columns(rows, column_scores, intent)
            selected_rows = [
                row
                for row in selected_rows
                if include_sensitive
                or not row.sensitive
                or row.column_name == "project_id"
            ]
            tables.append(
                RetrievedTable(
                    schema_name=schema_name,
                    table=table_name,
                    aliases=list(dict.fromkeys(aliases)),
                    score=score,
                    feature_count_estimate=(
                        geometry_row.feature_count_estimate
                        if geometry_row
                        else rows[0].feature_count_estimate
                    ),
                    extent=geometry_row.extent_json if geometry_row else rows[0].extent_json,
                    columns=[self._column(row) for row in selected_rows],
                )
            )
            matched_terms.extend([table_name, *aliases])

        tables.sort(key=lambda table: (-table.score, table.table))
        return RetrievedSchema(
            data_source_id=data_source_id,
            tables=tables,
            matched_terms=sorted(set(matched_terms)),
        )

    @staticmethod
    def _table_score(table: str, aliases: list[str], hints: set[str]) -> float:
        if table.lower() in hints:
            return 10
        if any(alias.lower() in hints for alias in aliases):
            return 9
        if any(hint in table.lower() or table.lower() in hint for hint in hints):
            return 5
        return 0

    @staticmethod
    def _column_score(
        table: str,
        column: str,
        semantic_aliases: list[str] | None,
        requested: set[str],
    ) -> float:
        if column.lower() in requested:
            return 4
        aliases = set(value.lower() for value in semantic_aliases or [])
        aliases.update(value.lower() for value in COLUMN_ALIASES.get((table, column), []))
        return 3 if aliases & requested else 0

    @staticmethod
    def _select_columns(
        rows: list[Any], scores: dict[str, float], intent: QueryIntent
    ) -> list[Any]:
        if intent.query_type == "metadata" or not scores:
            return rows
        selected: list[Any] = []
        for row in rows:
            if (
                row.column_name in scores
                or row.primary_key
                or row.column_name in {"name", "project_id"}
            ):
                selected.append(row)
            elif intent.output_type == "layer" and row.geometry_column:
                selected.append(row)
            elif intent.spatial_relation and row.geometry_column:
                selected.append(row)
        return selected or rows[:8]

    @staticmethod
    def _column(row: Any) -> RetrievedColumn:
        return RetrievedColumn(
            column=row.column_name,
            data_type=row.data_type,
            nullable=row.nullable,
            primary_key=row.primary_key,
            semantic_aliases=list(row.semantic_aliases_json or []),
            unit=row.unit,
            queryable=row.queryable,
            sensitive=row.sensitive,
            geometry_column=row.geometry_column,
            geometry_type=row.geometry_type,
            srid=row.srid,
            coordinate_dimension=row.coordinate_dimension,
            spatial_index=row.spatial_index,
        )
