from __future__ import annotations

import re
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.algorithm.providers.base import ProviderAlgorithm
from app.db.models import AlgorithmImportDraft


def _now() -> datetime:
    return datetime.now(UTC)


def _suggested_name(provider: str, source_algorithm_id: str) -> str:
    suffix = re.sub(r"[^a-z0-9_]+", "_", source_algorithm_id.lower()).strip("_")
    return f"{provider}.{suffix}"[:128]


def serialize_import_draft(row: AlgorithmImportDraft) -> dict[str, Any]:
    return {
        "id": row.id,
        "provider": row.provider,
        "source_algorithm_id": row.source_algorithm_id,
        "provider_version": row.provider_version,
        "suggested_name": row.suggested_name,
        "label": row.label,
        "description": row.description,
        "contract": row.contract_json or {},
        "status": row.status,
        "owner_id": row.owner_id,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


class AlgorithmImportDraftService:
    """Persist provider metadata without making discovered code executable."""

    def create(
        self,
        session: Session,
        algorithm: ProviderAlgorithm,
        *,
        owner_id: str,
        suggested_name: str | None = None,
    ) -> dict[str, Any]:
        now = _now()
        payload = asdict(algorithm)
        raw_metadata = payload.pop("raw_metadata", {})
        row = AlgorithmImportDraft(
            id=f"algorithm_import_{uuid4().hex[:20]}",
            provider=algorithm.provider,
            source_algorithm_id=algorithm.source_algorithm_id,
            provider_version=algorithm.provider_version,
            suggested_name=(
                suggested_name.strip()
                if suggested_name and suggested_name.strip()
                else _suggested_name(algorithm.provider, algorithm.source_algorithm_id)
            ),
            label=algorithm.label,
            description=algorithm.description,
            contract_json=payload,
            raw_metadata_json=raw_metadata,
            status="pending",
            owner_id=owner_id,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return serialize_import_draft(row)

    def list(
        self,
        session: Session,
        *,
        provider: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        statement = select(AlgorithmImportDraft)
        if provider:
            statement = statement.where(AlgorithmImportDraft.provider == provider)
        if status:
            statement = statement.where(AlgorithmImportDraft.status == status)
        statement = statement.order_by(AlgorithmImportDraft.created_at.desc())
        return [serialize_import_draft(row) for row in session.scalars(statement).all()]


algorithm_import_drafts = AlgorithmImportDraftService()
