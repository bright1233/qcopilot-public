from __future__ import annotations

from typing import Any

from sqlalchemy.types import UserDefinedType


class PgVectorType(UserDefinedType):
    """Minimal SQLAlchemy type for the server-side pgvector extension."""

    cache_ok = True

    def __init__(self, dimensions: int = 128) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **kwargs: Any) -> str:
        return f"vector({self.dimensions})"

    def bind_processor(self, dialect: Any):
        def process(value: list[float] | None) -> str | None:
            if value is None:
                return None
            return "[" + ",".join(f"{float(item):.12g}" for item in value) + "]"

        return process


class TSVectorType(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kwargs: Any) -> str:
        return "tsvector"

    def result_processor(self, dialect: Any, coltype: Any):
        def process(value: str | None) -> str | None:
            return value

        return process
