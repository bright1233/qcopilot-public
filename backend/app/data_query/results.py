from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.data_query.executor import RawQueryExecution
from app.db.models import QueryResultRecord
from app.db.session import build_engine


class ResultColumn(BaseModel):
    name: str
    data_type: str | None = None
    display_name: str | None = None


class SpatialResult(BaseModel):
    geometry_type: str
    srid: int
    feature_count: int
    bbox: list[float] | None = None
    layer_id: str | None = None
    feature_endpoint: str | None = None
    display_field: str | None = None


class QueryResult(BaseModel):
    result_id: str
    query_type: str
    columns: list[ResultColumn]
    rows: list[dict[str, Any]]
    total_returned: int
    truncated: bool
    statistics: dict[str, Any] = Field(default_factory=dict)
    spatial: SpatialResult | None = None
    execution_ms: int
    warnings: list[str] = Field(default_factory=list)


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    return value


def _geometry_info(
    rows: list[dict[str, Any]], geometry_column: str = "geom"
) -> tuple[str | None, list[float] | None]:
    geometries: list[dict[str, Any]] = []
    for row in rows:
        value = row.get(geometry_column)
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                continue
        if isinstance(value, dict) and value.get("type") and value.get("coordinates") is not None:
            geometries.append(value)
    if not geometries:
        return None, None
    coordinates: list[float] = []

    def walk(value: Any) -> None:
        if isinstance(value, (int, float)):
            coordinates.append(float(value))
        elif isinstance(value, list):
            for item in value:
                walk(item)

    for geometry in geometries:
        walk(geometry["coordinates"])
    if len(coordinates) < 2:
        return geometries[0]["type"], None
    xs = coordinates[0::2]
    ys = coordinates[1::2]
    return geometries[0]["type"], [min(xs), min(ys), max(xs), max(ys)]


class ResultNormalizer:
    def normalize(
        self,
        execution: RawQueryExecution,
        *,
        result_id: str | None = None,
        query_type: str,
        srid: int | None = None,
        feature_endpoint: str | None = None,
    ) -> QueryResult:
        rows = [_json_value(row) for row in execution.rows]
        geometry_type, bbox = _geometry_info(rows)
        spatial = None
        if geometry_type:
            spatial = SpatialResult(
                geometry_type=geometry_type,
                srid=srid or 0,
                feature_count=execution.row_count,
                bbox=bbox,
                feature_endpoint=feature_endpoint,
            )
        statistics: dict[str, Any] = {"row_count": execution.row_count}
        if execution.cost:
            statistics["total_cost"] = execution.cost.total_cost
            statistics["estimated_rows"] = execution.cost.estimated_rows
        return QueryResult(
            result_id=result_id or f"result_{uuid.uuid4().hex[:16]}",
            query_type=query_type,
            columns=[ResultColumn(name=name) for name in execution.columns],
            rows=rows,
            total_returned=execution.row_count,
            truncated=execution.truncated,
            statistics=statistics,
            spatial=spatial,
            execution_ms=execution.execution_ms,
            warnings=execution.warnings,
        )


class QueryResultStore:
    def __init__(self, database_url: str | None = None) -> None:
        engine = build_engine(database_url)
        self.session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def save(
        self,
        result: QueryResult,
        *,
        task_id: str,
        project_id: str,
        data_source_id: str,
        query_type: str,
        query_plan: dict[str, Any],
        schema_version: str,
        safe_sql: str,
        expires_hours: int = 24,
    ) -> QueryResult:
        geometry = result.spatial
        record = QueryResultRecord(
            id=result.result_id,
            task_id=task_id,
            project_id=project_id,
            data_source_id=data_source_id,
            query_type=query_type,
            query_plan_json=query_plan,
            schema_version=schema_version,
            safe_sql_hash=hashlib.sha256(safe_sql.encode()).hexdigest(),
            row_count=result.total_returned,
            geometry_type=geometry.geometry_type if geometry else None,
            srid=geometry.srid if geometry else None,
            bbox_json=geometry.bbox if geometry else None,
            status="completed",
            rows_json=result.rows,
            created_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + timedelta(hours=expires_hours),
        )
        with self.session_factory() as session:
            session.add(record)
            session.commit()
        return result

    def get(self, result_id: str, *, project_id: str) -> QueryResultRecord | None:
        with self.session_factory() as session:
            record = session.scalar(
                select(QueryResultRecord).where(
                    QueryResultRecord.id == result_id,
                    QueryResultRecord.project_id == project_id,
                )
            )
            if record is not None:
                session.expunge(record)
            return record

    def features(
        self, result_id: str, *, project_id: str, offset: int, limit: int
    ) -> list[dict[str, Any]]:
        record = self.get(result_id, project_id=project_id)
        if record is None or not record.rows_json:
            return []
        return list(record.rows_json[offset : offset + limit])
