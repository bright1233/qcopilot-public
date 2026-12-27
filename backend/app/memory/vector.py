"""Scoped vector indexing and hybrid memory recall.

The source of truth remains ``memory_records``.  PostgreSQL uses the native
``embedding_v2 vector(1024)`` column and HNSW index created by the M3
migration; SQLite and development databases use the JSON copy with a bounded
cosine calculation so tests and local runs do not need pgvector.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text

from app.core.config import Settings, get_settings
from app.core.metrics import metrics_registry
from app.db.models.project import MemoryRecord
from app.memory.release import MemoryReleaseGate
from app.memory.service import (
    _READABLE_STATUSES,
    MemoryRepository,
    _is_expired,
    _scope_predicate,
    _to_dict,
)
from app.rag.embedding.gateway import (
    EmbeddingConfig,
    EmbeddingGateway,
    EmbeddingUnavailableError,
)


def _decode_vector(value: Any) -> list[float] | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            stripped = value.strip().strip("[]")
            if not stripped:
                return None
            try:
                value = [float(item) for item in stripped.split(",")]
            except ValueError:
                return None
    if not isinstance(value, Sequence) or isinstance(value, (bytes, bytearray)):
        return None
    try:
        return [float(item) for item in value]
    except (TypeError, ValueError):
        return None


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    denominator = math.sqrt(sum(value * value for value in left)) * math.sqrt(
        sum(value * value for value in right)
    )
    if denominator == 0:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / denominator


class MemoryVectorService:
    """Index and recall memory vectors without weakening scope filters."""

    def __init__(
        self,
        repository: MemoryRepository,
        *,
        settings: Settings | None = None,
        gateway: EmbeddingGateway | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or get_settings()
        if self.settings.memory_embedding_dimension != 1024:
            raise ValueError("memory_embedding_dimension must be 1024 for embedding_v2")
        if gateway is not None:
            self.gateway = gateway
        else:
            config = EmbeddingConfig.from_settings(self.settings)
            # Memory vectors have their own model/version metadata. Keep the
            # existing provider and endpoint settings but enforce the v2 space.
            config = config.model_copy(
                update={
                    "model": self.settings.memory_embedding_model or config.model,
                    "dimension": self.settings.memory_embedding_dimension,
                    "storage_column": "embedding_v2",
                }
            )
            self.gateway = EmbeddingGateway(config)

    def enabled_for(self, project_id: str) -> bool:
        return MemoryReleaseGate(self.settings).vector_enabled(project_id)

    async def index_record(self, memory_id: str, *, force: bool = False) -> dict[str, Any]:
        with self.repository.session_factory() as session:
            project = session.scalar(
                select(MemoryRecord.project_id).where(MemoryRecord.id == memory_id)
            )
        if not project or not self.enabled_for(str(project)):
            return {"memory_id": memory_id, "status": "disabled"}
        with self.repository.session_factory() as session:
            record = session.scalar(select(MemoryRecord).where(MemoryRecord.id == memory_id))
            if record is None:
                return {"memory_id": memory_id, "status": "missing"}
            if (
                record.status not in _READABLE_STATUSES
                or _is_expired(record)
                or record.sensitivity == "secret"
                or (record.last_confirmed_at is None and not record.source_refs_json)
            ):
                return {"memory_id": memory_id, "status": "skipped"}
            if (
                not force
                and record.embedding_status == "ready"
                and record.embedding_model == self.gateway.space.model
                and record.embedding_dimension == self.gateway.space.dimension
            ):
                return {"memory_id": memory_id, "status": "ready"}
            content = " ".join(
                item for item in (record.memory_key or "", record.content) if item
            )
            expected_version = int(record.version)
            expected_digest = str(record.dedupe_hash or "")
            record.embedding_status = "processing"
            record.embedding_model = self.gateway.space.model
            record.embedding_dimension = self.gateway.space.dimension
            record.updated_at = datetime.now(UTC)
            session.commit()

        try:
            vector = await self.gateway.embed_documents([content])
            values = vector[0]
            with self.repository.session_factory() as session:
                record = session.scalar(select(MemoryRecord).where(MemoryRecord.id == memory_id))
                if record is None:
                    return {"memory_id": memory_id, "status": "missing"}
                if (
                    int(record.version) != expected_version
                    or str(record.dedupe_hash or "") != expected_digest
                    or record.status not in _READABLE_STATUSES
                    or _is_expired(record)
                ):
                    return {"memory_id": memory_id, "status": "stale"}
                record.embedding_json = values
                record.embedding_v2 = values
                record.embedding_status = "ready"
                record.embedding_model = self.gateway.space.model
                record.embedding_dimension = self.gateway.space.dimension
                record.updated_at = datetime.now(UTC)
                session.commit()
            metrics_registry.inc("qcopilot_memory_embedding_ready_total")
            return {
                "memory_id": memory_id,
                "status": "ready",
                "model": self.gateway.space.model,
                "dimension": self.gateway.space.dimension,
            }
        except Exception as exc:  # noqa: BLE001 - worker must leave processing state
            with self.repository.session_factory() as session:
                record = session.scalar(select(MemoryRecord).where(MemoryRecord.id == memory_id))
                if record is not None:
                    record.embedding_status = "failed"
                    record.updated_at = datetime.now(UTC)
                    session.commit()
            metrics_registry.inc(
                "qcopilot_memory_embedding_failed_total",
                labels={"error_type": type(exc).__name__},
            )
            return {"memory_id": memory_id, "status": "failed", "reason": type(exc).__name__}

    async def recall(
        self,
        *,
        project_id: str,
        user_id: str,
        conversation_id: str | None = None,
        query: str,
        memory_type: str | None = None,
        category: str | None = None,
        limit: int = 10,
    ) -> tuple[list[dict[str, Any]], int]:
        if not self.enabled_for(project_id) or not query.strip():
            return [], 0
        try:
            query_vector = await self.gateway.embed_query(query)
        except (EmbeddingUnavailableError, ValueError, TypeError) as exc:
            metrics_registry.inc(
                "qcopilot_memory_embedding_degraded_total",
                labels={"error_type": type(exc).__name__},
            )
            return [], 0

        with self.repository.session_factory() as session:
            bind = session.get_bind()
            rows: list[MemoryRecord]
            if bind is not None and bind.dialect.name == "postgresql":
                rows = self._native_pgvector_rows(
                    session,
                    project_id=project_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    vector=query_vector,
                    limit=limit,
                    memory_type=memory_type,
                    category=category,
                )
            else:
                filters = [
                    _scope_predicate(
                        project_id=project_id,
                        user_id=user_id,
                        conversation_id=conversation_id,
                        enforce_memory_lifecycle=True,
                    ),
                    MemoryRecord.status.in_(_READABLE_STATUSES),
                ]
                candidates = session.scalars(select(MemoryRecord).where(*filters)).all()
                rows = [
                    record
                    for record in candidates
                    if not _is_expired(record)
                    and record.sensitivity != "secret"
                    and (record.last_confirmed_at is not None or record.source_refs_json)
                ]
                scored: list[tuple[float, MemoryRecord]] = []
                for record in rows:
                    vector = _decode_vector(record.embedding_json or record.embedding_v2)
                    if vector is None:
                        continue
                    if memory_type and record.memory_type != memory_type:
                        continue
                    if category and record.category != category:
                        continue
                    score = cosine_similarity(query_vector, vector)
                    if score > 0:
                        scored.append((score, record))
                scored.sort(key=lambda item: (item[0], item[1].updated_at), reverse=True)
                rows = [record for _score, record in scored[: max(1, min(limit, 50))]]
            result = []
            for record in rows:
                item = _to_dict(record)
                item["match_method"] = "vector"
                result.append(item)
            return result, len(result)

    def _native_pgvector_rows(
        self,
        session: Any,
        *,
        project_id: str,
        user_id: str,
        conversation_id: str | None,
        vector: Sequence[float],
        limit: int,
        memory_type: str | None,
        category: str | None,
    ) -> list[MemoryRecord]:
        query = "[" + ",".join(f"{float(value):.12g}" for value in vector) + "]"
        ids = session.execute(
            text(
                "SELECT id FROM memory_records "
                "WHERE project_id = :project_id "
                "AND status IN ('active', 'corrected') "
                "AND (expires_at IS NULL OR expires_at > CURRENT_TIMESTAMP) "
                "AND sensitivity <> 'secret' "
                "AND (last_confirmed_at IS NOT NULL OR "
                "COALESCE(jsonb_array_length("
                "COALESCE(source_refs_json::jsonb, '[]'::jsonb)), 0) > 0) "
                "AND ((scope_type = 'user' AND user_id = :user_id) "
                "OR (scope_type = 'project' AND visibility = 'project')) "
                "AND (memory_type = 'long_term' OR "
                "(memory_type IN ('working', 'session') AND session_id = :conversation_id)) "
                "AND (CAST(:memory_type AS TEXT) IS NULL OR memory_type = :memory_type) "
                "AND (CAST(:category AS TEXT) IS NULL OR category = :category) "
                "AND embedding_v2 IS NOT NULL "
                "ORDER BY embedding_v2 <=> CAST(:query_vector AS vector) "
                "LIMIT :limit"
            ),
            {
                "project_id": project_id,
                "user_id": user_id,
                "conversation_id": conversation_id,
                "query_vector": query,
                "memory_type": memory_type,
                "category": category,
                "limit": max(1, min(limit, 50)),
            },
        ).scalars().all()
        if not ids:
            return []
        records = session.scalars(select(MemoryRecord).where(MemoryRecord.id.in_(ids))).all()
        by_id = {record.id: record for record in records}
        return [by_id[memory_id] for memory_id in ids if memory_id in by_id]

    async def rebuild(
        self,
        *,
        project_id: str | None = None,
        batch_size: int = 50,
        after_id: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        if not self.settings.memory_vector_enabled:
            return {"status": "disabled", "processed": 0, "next_after_id": after_id}
        with self.repository.session_factory() as session:
            filters: list[Any] = [
                MemoryRecord.status.in_(_READABLE_STATUSES),
                MemoryRecord.embedding_status != "ready" if not force else True,
            ]
            if project_id:
                filters.append(MemoryRecord.project_id == project_id)
            if after_id:
                filters.append(MemoryRecord.id > after_id)
            ids = session.scalars(
                select(MemoryRecord.id)
                .where(*filters)
                .order_by(MemoryRecord.id)
                .limit(max(1, min(batch_size, 500)))
            ).all()
        processed = 0
        for memory_id in ids:
            await self.index_record(str(memory_id), force=force)
            processed += 1
        return {
            "status": "completed",
            "processed": processed,
            "next_after_id": str(ids[-1]) if ids else after_id,
        }


__all__ = ["MemoryVectorService", "cosine_similarity"]
