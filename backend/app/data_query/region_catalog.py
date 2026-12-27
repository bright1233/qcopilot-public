"""Structured region lookup for natural-language spatial queries."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import SpatialRegion, SpatialRegionAlias
from app.db.session import build_engine


@dataclass(frozen=True)
class SpatialRegionMatch:
    region_id: str
    name: str
    name_short: str | None
    region_type: str
    region_type_name: str | None
    source_table: str | None
    source_id: str | None
    region_code: str | None
    geometry: str | None
    metadata: dict[str, Any]
    aliases: tuple[str, ...]
    confidence: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.region_id,
            "name": self.name,
            "name_short": self.name_short,
            "region_type": self.region_type,
            "region_type_name": self.region_type_name,
            "source_table": self.source_table,
            "source_id": self.source_id,
            "region_code": self.region_code,
            "geometry": self.geometry,
            "metadata": self.metadata,
            "aliases": list(self.aliases),
            "confidence": self.confidence,
        }


class SpatialRegionCatalog:
    def __init__(
        self, database_url: str | None = None, settings: Settings | None = None
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = sessionmaker(
            bind=build_engine(database_url or self.settings.database_url),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def search(
        self,
        query: str,
        *,
        project_id: str | None = None,
        region_type: str | None = None,
        limit: int = 20,
    ) -> list[SpatialRegionMatch]:
        text = query.strip()
        if not text:
            return []
        with self.session_factory() as session:
            statement = select(SpatialRegion).where(
                or_(
                    SpatialRegion.name.ilike(f"%{text}%"),
                    SpatialRegion.name_short.ilike(f"%{text}%"),
                    SpatialRegion.id.in_(
                        select(SpatialRegionAlias.region_id).where(
                            SpatialRegionAlias.alias.ilike(f"%{text}%"),
                            SpatialRegionAlias.status == "published",
                        )
                    ),
                )
            )
            if region_type:
                statement = statement.where(SpatialRegion.region_type == region_type)
            rows = list(session.scalars(statement.limit(max(limit * 3, limit))))
            aliases_by_region = self._aliases(session, [row.id for row in rows])

        matches: list[SpatialRegionMatch] = []
        for row in rows:
            metadata = dict(row.metadata_json or {})
            if project_id and metadata.get("project_id") not in {None, project_id}:
                continue
            aliases = tuple(sorted(set(aliases_by_region.get(row.id, []))))
            values = (row.name, row.name_short or "", *aliases)
            normalized = text.casefold()
            if row.name.casefold() == normalized:
                confidence = 1.0
            elif any(value and value.casefold() == normalized for value in values[1:]):
                confidence = 0.98
            else:
                confidence = 0.82
            matches.append(
                SpatialRegionMatch(
                    region_id=row.id,
                    name=row.name,
                    name_short=row.name_short,
                    region_type=row.region_type,
                    region_type_name=row.region_type_name,
                    source_table=row.source_table,
                    source_id=row.source_id,
                    region_code=row.region_code,
                    geometry=row.geometry,
                    metadata=metadata,
                    aliases=aliases,
                    confidence=confidence,
                )
            )
        return sorted(matches, key=lambda item: (-item.confidence, item.name))[:limit]

    def match_in_text(
        self,
        text: str,
        *,
        project_id: str | None = None,
        region_type: str | None = None,
        limit: int = 5,
    ) -> list[SpatialRegionMatch]:
        """Find governed region names/aliases embedded in a natural-language question.

        ``search`` is intended for a user-entered catalog query and therefore
        uses a substring predicate against the complete input.  Intent parsing
        needs the inverse operation (``查询招远市的金矿`` -> ``招远市``), so this
        method loads the small governed region index and performs a bounded,
        longest-token-first match in Python.  It keeps the matching deterministic
        and avoids sending user text into an unconstrained SQL LIKE expression.
        """

        normalized = text.strip().casefold()
        if not normalized:
            return []
        try:
            with self.session_factory() as session:
                statement = select(SpatialRegion)
                if region_type:
                    statement = statement.where(SpatialRegion.region_type == region_type)
                rows = list(session.scalars(statement))
                aliases_by_region = self._aliases(session, [row.id for row in rows])
        except SQLAlchemyError:
            # Parsing a query must remain available while the catalog migration
            # is being rolled out to another environment.  The resolver will
            # then ask for an explicit region/layer instead of guessing.
            return []

        matches: list[SpatialRegionMatch] = []
        for row in rows:
            metadata = dict(row.metadata_json or {})
            if project_id and metadata.get("project_id") not in {None, project_id}:
                continue
            aliases = tuple(sorted(set(aliases_by_region.get(row.id, []))))
            candidates = [row.name, row.name_short or "", *aliases]
            candidates = sorted(
                {candidate.strip() for candidate in candidates if candidate and candidate.strip()},
                key=lambda value: (-len(value), value),
            )
            matched = next(
                (candidate for candidate in candidates if candidate.casefold() in normalized),
                None,
            )
            if matched is None:
                continue
            confidence = 1.0 if matched.casefold() == normalized else 0.98
            if matched.casefold() == (row.name_short or "").casefold():
                confidence = 0.98
            elif matched.casefold() not in {
                row.name.casefold(),
                *(alias.casefold() for alias in aliases),
            }:
                confidence = 0.82
            matches.append(
                SpatialRegionMatch(
                    region_id=row.id,
                    name=row.name,
                    name_short=row.name_short,
                    region_type=row.region_type,
                    region_type_name=row.region_type_name,
                    source_table=row.source_table,
                    source_id=row.source_id,
                    region_code=row.region_code,
                    geometry=row.geometry,
                    metadata=metadata,
                    aliases=aliases,
                    confidence=confidence,
                )
            )
        return sorted(
            matches,
            key=lambda item: (-item.confidence, -len(item.name), item.name),
        )[:limit]

    def upsert_aliases(
        self,
        region_id: str,
        aliases: list[str],
        *,
        alias_type: str = "manual",
        source: str = "",
        confidence: float = 1.0,
    ) -> int:
        from datetime import UTC, datetime

        now = datetime.now(UTC)
        values = sorted({alias.strip() for alias in aliases if alias.strip()})
        with self.session_factory() as session:
            if session.get(SpatialRegion, region_id) is None:
                raise KeyError(f"spatial region not found: {region_id}")
            for alias in values:
                digest = hashlib.sha256(f"{region_id}:{alias}".encode()).hexdigest()[:32]
                row = session.get(SpatialRegionAlias, f"region_alias_{digest}")
                if row is None:
                    row = SpatialRegionAlias(
                        id=f"region_alias_{digest}",
                        region_id=region_id,
                        alias=alias,
                    )
                    session.add(row)
                row.alias_type = alias_type
                row.source = source
                row.confidence = confidence
                row.status = "published"
                row.updated_at = now
                if row.created_at is None:
                    row.created_at = now
            session.commit()
        return len(values)

    @staticmethod
    def _aliases(session: Session, region_ids: list[str]) -> dict[str, list[str]]:
        if not region_ids:
            return {}
        rows = session.scalars(
            select(SpatialRegionAlias).where(
                SpatialRegionAlias.region_id.in_(region_ids),
                SpatialRegionAlias.status == "published",
            )
        )
        values: dict[str, list[str]] = {}
        for row in rows:
            values.setdefault(row.region_id, []).append(row.alias)
        return values


spatial_region_catalog = SpatialRegionCatalog()
