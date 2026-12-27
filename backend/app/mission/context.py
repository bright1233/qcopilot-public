from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.models import MissionContextItem

ContextItemType = Literal[
    "project_metadata",
    "user_input",
    "fact",
    "data_result",
    "citation",
    "workflow_artifact",
    "mcp_result",
    "report_artifact",
    "decision",
    "manual_override",
    "warning",
]


class ContextSecurityError(ValueError):
    """Raised when a ContextRef violates project or evidence boundaries."""


class ContextRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    ref_type: str = Field(min_length=1, max_length=64)
    ref_id: str = Field(min_length=1, max_length=255)
    project_id: str = Field(min_length=1, max_length=64)
    mission_run_id: str = Field(min_length=1, max_length=96)
    source_version: str | None = None


class ContextItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    item_type: ContextItemType
    key: str = Field(min_length=1, max_length=128)
    summary: str = Field(default="", max_length=4000)
    value: dict[str, Any]
    source_ref: ContextRef | None = None


class SharedMissionContext:
    """Bounded structured collaboration context, never an unbounded chat log."""

    _FORBIDDEN_KEYS = {"chain_of_thought", "private_reasoning", "scratchpad", "raw_chat"}

    def __init__(self, *, project_id: str, mission_run_id: str) -> None:
        self.project_id = project_id
        self.mission_run_id = mission_run_id
        self._items: dict[str, ContextItem] = {}

    def add_fact(self, key: str, value: Any, source_ref: ContextRef) -> ContextItem:
        return self.add_structured("fact", key, {"value": value}, source_ref)

    def add_structured(
        self,
        item_type: ContextItemType,
        key: str,
        value: dict[str, Any],
        source_ref: ContextRef | None = None,
        *,
        summary: str = "",
    ) -> ContextItem:
        self._check_scope(source_ref)
        if self._FORBIDDEN_KEYS.intersection(value):
            raise ContextSecurityError("private reasoning or raw chat cannot enter Mission Context")
        item = ContextItem(
            item_type=item_type,
            key=key,
            summary=summary,
            value=value,
            source_ref=source_ref,
        )
        self._items[key] = item
        return item

    def get(self, key: str) -> ContextItem:
        try:
            return self._items[key]
        except KeyError as exc:
            raise KeyError(f"context item not found: {key}") from exc

    def items(self) -> list[ContextItem]:
        return list(self._items.values())

    def _check_scope(self, source_ref: ContextRef | None) -> None:
        if source_ref is None:
            raise ContextSecurityError("structured Mission Context requires a SourceRef")
        if (
            source_ref.project_id != self.project_id
            or source_ref.mission_run_id != self.mission_run_id
        ):
            raise ContextSecurityError("ContextRef belongs to another project or Mission run")


class MissionContextRepository:
    def __init__(self, database_url: str) -> None:
        self.engine = create_engine(database_url, pool_pre_ping=True)
        self.session_factory = sessionmaker(
            bind=self.engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    def save(self, context: SharedMissionContext) -> None:
        with self.session_factory() as session:
            for item in context.items():
                if item.source_ref is None:
                    raise ContextSecurityError("cannot persist ContextItem without SourceRef")
                existing = session.scalar(
                    select(MissionContextItem).where(
                        MissionContextItem.mission_run_id == context.mission_run_id,
                        MissionContextItem.item_key == item.key,
                    )
                )
                values = {
                    "mission_run_id": context.mission_run_id,
                    "project_id": context.project_id,
                    "item_type": item.item_type,
                    "item_key": item.key,
                    "summary": item.summary,
                    "value_json": item.value,
                    "source_ref_json": item.source_ref.model_dump(mode="json"),
                    "created_by": "mission",
                    "created_at": datetime.now(UTC),
                }
                if existing is None:
                    session.add(
                        MissionContextItem(id=f"mission_context_{uuid4().hex[:24]}", **values)
                    )
                else:
                    if existing.project_id != context.project_id:
                        raise ContextSecurityError("ContextItem project scope mismatch")
                    for key, value in values.items():
                        setattr(existing, key, value)
            session.commit()

    def list(self, mission_run_id: str, *, project_id: str) -> list[ContextItem]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(MissionContextItem)
                .where(
                    MissionContextItem.mission_run_id == mission_run_id,
                    MissionContextItem.project_id == project_id,
                )
                .order_by(MissionContextItem.created_at)
            ).all()
            if not rows:
                any_row = session.scalar(
                    select(MissionContextItem).where(
                        MissionContextItem.mission_run_id == mission_run_id
                    )
                )
                if any_row is not None and any_row.project_id != project_id:
                    raise ContextSecurityError("cross-project Mission Context access denied")
            return [
                ContextItem(
                    item_type=row.item_type,
                    key=row.item_key,
                    summary=row.summary,
                    value=row.value_json,
                    source_ref=ContextRef.model_validate(row.source_ref_json),
                )
                for row in rows
            ]
