from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import and_, create_engine, func, inspect, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.metrics import metrics_registry
from app.db.models import MemoryRecord
from app.db.models.project import ConversationSummary, MemoryAuditEvent, MemoryCandidate
from app.platform.outbox import OutboxMessageInput, OutboxRepository

_READABLE_STATUSES = ("active", "corrected")
_MEMORY_SCOPES = {"user", "project"}
_MEMORY_VISIBILITIES = {"private", "project"}
_MEMORY_SENSITIVITIES = {"normal", "personal", "secret"}
_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_ -]?key|access[_ -]?token|refresh[_ -]?token|password|secret)\s*[:=]"),
    re.compile(r"\b(sk-[A-Za-z0-9]{16,}|AKIA[A-Z0-9]{12,})\b"),
)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value else ""


def _memory_id() -> str:
    return f"memory_{uuid4().hex}"


def _candidate_id() -> str:
    return f"candidate_{uuid4().hex}"


def _audit_id() -> str:
    return f"memory_audit_{uuid4().hex}"


def normalize_memory_content(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).casefold()


def contains_sensitive_memory(value: str) -> bool:
    """Return whether content looks like a credential or secret."""

    return any(pattern.search(value) for pattern in _SECRET_PATTERNS)


def memory_dedupe_hash(
    *,
    project_id: str,
    scope_type: str,
    memory_key: str | None,
    content: str,
    owner_id: str | None = None,
) -> str:
    payload = "|".join(
        (
            project_id.strip(),
            scope_type.strip().lower(),
            (owner_id or "").strip() if scope_type == "user" else "",
            (memory_key or "").strip().lower(),
            normalize_memory_content(content),
        )
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _is_expired(record: MemoryRecord, now: datetime | None = None) -> bool:
    if record.expires_at is None:
        return False
    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    current = now or _now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return expires_at <= current


def _score(record: MemoryRecord, query: str) -> int:
    content = (record.normalized_content or record.content).casefold()
    refs = [str(item).casefold() for item in record.source_refs_json or []]
    key = str(record.memory_key or "").casefold()
    haystack = " ".join([content, key, *refs])
    normalized = query.strip().casefold()
    score = 0
    if normalized and normalized in haystack:
        score += 10
    for token in normalized.split():
        if token and token in haystack:
            score += 1
    return score


def _to_dict(record: MemoryRecord) -> dict[str, Any]:
    return {
        "id": record.id,
        "project_id": record.project_id,
        "session_id": record.session_id,
        "user_id": record.user_id,
        "memory_type": record.memory_type,
        "category": record.category,
        "content": record.content,
        "source_refs": [str(item) for item in (record.source_refs_json or [])],
        "confidence": record.confidence,
        "version": record.version,
        "status": record.status,
        "scope_type": record.scope_type,
        "visibility": record.visibility,
        "memory_key": record.memory_key,
        "normalized_content": record.normalized_content,
        "source_type": record.source_type,
        "source_id": record.source_id,
        "source_version": record.source_version,
        "confidence_reason": record.confidence_reason,
        "sensitivity": record.sensitivity,
        "expires_at": _iso(record.expires_at),
        "last_confirmed_at": _iso(record.last_confirmed_at),
        "supersedes_id": record.supersedes_id,
        "dedupe_hash": record.dedupe_hash,
        "policy_version": record.policy_version,
        "embedding_status": record.embedding_status,
        "embedding_model": record.embedding_model,
        "embedding_dimension": record.embedding_dimension,
        "metadata": dict(record.metadata_json or {}),
        "created_at": _iso(record.created_at),
        "updated_at": _iso(record.updated_at),
    }


def _scope_predicate(
    *,
    project_id: str,
    user_id: str,
    include_project_shared: bool = True,
    conversation_id: str | None = None,
    enforce_memory_lifecycle: bool = False,
) -> Any:
    """Build the visibility predicate before any ranking is performed."""

    predicates = [
        and_(MemoryRecord.scope_type == "user", MemoryRecord.user_id == user_id),
    ]
    if include_project_shared:
        predicates.append(
            and_(
                MemoryRecord.scope_type == "project",
                MemoryRecord.visibility == "project",
            )
        )
    scope_filter = and_(MemoryRecord.project_id == project_id, or_(*predicates))
    if not enforce_memory_lifecycle:
        return scope_filter
    if conversation_id:
        lifecycle_filter = or_(
            MemoryRecord.memory_type == "long_term",
            and_(
                MemoryRecord.memory_type.in_(("working", "session")),
                MemoryRecord.session_id == conversation_id,
            ),
        )
    else:
        # A caller without a conversation identity may only recall durable
        # long-term memory.  This prevents temporary memory from leaking into
        # administrative or legacy recall paths.
        lifecycle_filter = MemoryRecord.memory_type == "long_term"
    return and_(scope_filter, lifecycle_filter)


def _validate_memory_scope(
    *, scope_type: str, visibility: str, user_id: str | None, sensitivity: str
) -> None:
    if scope_type not in _MEMORY_SCOPES:
        raise ValueError("memory scope must be user or project")
    if visibility not in _MEMORY_VISIBILITIES:
        raise ValueError("memory visibility is invalid")
    if sensitivity not in _MEMORY_SENSITIVITIES:
        raise ValueError("memory sensitivity is invalid")
    if not user_id:
        raise ValueError("memory owner is required")
    if scope_type == "user" and visibility != "private":
        raise ValueError("user memory must be private")
    if scope_type == "project" and visibility != "project":
        raise ValueError("project memory must use project visibility")


class MemoryRepository:
    """PostgreSQL-backed memory source of truth; injected sessions are test-only."""

    def __init__(
        self,
        database_url: str | None = None,
        *,
        session_factory: Callable[[], Session] | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.database_url = database_url or self.settings.database_url
        if session_factory is not None:
            self.engine = None
            self.session_factory = session_factory
        else:
            connect_args = (
                {"connect_timeout": self.settings.database_connect_timeout}
                if self.database_url.startswith("postgresql")
                else {}
            )
            self.engine = create_engine(
                self.database_url,
                pool_pre_ping=True,
                connect_args=connect_args,
            )
            self.session_factory = sessionmaker(
                bind=self.engine,
                autoflush=False,
                autocommit=False,
                expire_on_commit=False,
            )

    def create(
        self,
        *,
        project_id: str,
        session_id: str | None,
        user_id: str,
        memory_type: str,
        category: str,
        content: str,
        source_refs: list[str],
        confidence: float | None,
        scope_type: str = "user",
        visibility: str = "private",
        memory_key: str | None = None,
        source_type: str | None = None,
        source_id: str | None = None,
        source_version: str | None = None,
        confidence_reason: str | None = None,
        sensitivity: str = "normal",
        expires_at: datetime | None = None,
        supersedes_id: str | None = None,
        policy_version: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        _validate_memory_scope(
            scope_type=scope_type,
            visibility=visibility,
            user_id=user_id,
            sensitivity=sensitivity,
        )
        now = _now()
        content = content.strip()
        if sensitivity != "secret" and contains_sensitive_memory(content):
            raise ValueError("secret-like content cannot be stored as ordinary memory")
        normalized = normalize_memory_content(content)
        dedupe_hash = memory_dedupe_hash(
            project_id=project_id,
            scope_type=scope_type,
            memory_key=memory_key,
            content=content,
            owner_id=user_id,
        )
        record = MemoryRecord(
            id=_memory_id(),
            project_id=project_id,
            session_id=session_id,
            user_id=user_id,
            memory_type=memory_type,
            category=category,
            content=content,
            source_refs_json=list(source_refs),
            confidence=confidence,
            version=1,
            status="active",
            scope_type=scope_type,
            visibility=visibility,
            memory_key=memory_key,
            normalized_content=normalized,
            source_type=source_type,
            source_id=source_id,
            source_version=source_version,
            confidence_reason=confidence_reason,
            sensitivity=sensitivity,
            expires_at=expires_at,
            last_confirmed_at=now if confidence is not None and confidence >= 0.9 else None,
            supersedes_id=supersedes_id,
            dedupe_hash=dedupe_hash,
            policy_version=policy_version or self.settings.memory_policy_version,
            embedding_status="pending" if self.settings.memory_vector_enabled else "disabled",
            embedding_model=self.settings.memory_embedding_model or None,
            embedding_dimension=(
                self.settings.memory_embedding_dimension
                if self.settings.memory_vector_enabled
                else None
            ),
            metadata_json=dict(metadata or {}),
            created_at=now,
            updated_at=now,
        )
        with self.session_factory() as session:
            existing = session.scalar(
                select(MemoryRecord).where(
                    MemoryRecord.project_id == project_id,
                    MemoryRecord.status.in_(_READABLE_STATUSES),
                    or_(
                        MemoryRecord.dedupe_hash == dedupe_hash,
                        and_(
                            MemoryRecord.dedupe_hash.is_(None),
                            MemoryRecord.scope_type == scope_type,
                            MemoryRecord.user_id == user_id,
                            MemoryRecord.memory_key == memory_key,
                            func.lower(func.trim(MemoryRecord.content)) == normalized,
                        ),
                    ),
                )
            )
            if existing is not None:
                existing.source_refs_json = list(
                    dict.fromkeys([*(existing.source_refs_json or []), *source_refs])
                )
                existing.updated_at = now
                existing.dedupe_hash = existing.dedupe_hash or dedupe_hash
                existing.normalized_content = existing.normalized_content or normalized
                session.commit()
                session.refresh(existing)
                result = _to_dict(existing)
                audit_id = existing.id
            else:
                session.add(record)
                self._enqueue_embedding(session, record)
                session.commit()
                session.refresh(record)
                result = _to_dict(record)
                audit_id = record.id
        self._safe_audit(
            action="create",
            project_id=project_id,
            user_id=user_id,
            memory_id=audit_id,
            digest=result.get("dedupe_hash"),
        )
        return result

    def list_records(
        self,
        *,
        project_id: str,
        user_id: str,
        memory_type: str | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        filters: list[Any] = [_scope_predicate(project_id=project_id, user_id=user_id)]
        if memory_type:
            filters.append(MemoryRecord.memory_type == memory_type)
        if status:
            filters.append(MemoryRecord.status == status)
        else:
            filters.append(MemoryRecord.status.in_(_READABLE_STATUSES))
        offset = (page - 1) * page_size
        with self.session_factory() as session:
            total = int(
                session.scalar(select(func.count()).select_from(MemoryRecord).where(*filters)) or 0
            )
            records = session.scalars(
                select(MemoryRecord)
                .where(*filters)
                .order_by(MemoryRecord.updated_at.desc(), MemoryRecord.created_at.desc())
                .offset(offset)
                .limit(page_size)
            ).all()
            fresh = [record for record in records if not _is_expired(record)]
            return [_to_dict(record) for record in fresh], len(fresh) if not status else total

    def get(
        self,
        memory_id: str,
        *,
        project_id: str | None = None,
        user_id: str | None = None,
        include_deleted: bool = False,
    ) -> dict[str, Any] | None:
        filters: list[Any] = [MemoryRecord.id == memory_id]
        if project_id:
            filters.append(MemoryRecord.project_id == project_id)
        if user_id:
            filters.append(
                or_(
                    MemoryRecord.user_id == user_id,
                    and_(
                        MemoryRecord.scope_type == "project", MemoryRecord.visibility == "project"
                    ),
                )
            )
        if not include_deleted:
            filters.append(MemoryRecord.status.in_(_READABLE_STATUSES))
        with self.session_factory() as session:
            record = session.scalar(select(MemoryRecord).where(*filters))
            return _to_dict(record) if record and not _is_expired(record) else None

    def update(
        self,
        memory_id: str,
        *,
        project_id: str,
        user_id: str,
        changes: dict[str, Any],
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            record = session.scalar(
                select(MemoryRecord).where(
                    MemoryRecord.id == memory_id,
                    MemoryRecord.project_id == project_id,
                    or_(
                        MemoryRecord.user_id == user_id,
                        and_(
                            MemoryRecord.scope_type == "project",
                            MemoryRecord.visibility == "project",
                        ),
                    ),
                    MemoryRecord.status.in_(_READABLE_STATUSES),
                )
            )
            if not record:
                return None
            if any(key in changes for key in ("scope_type", "visibility", "sensitivity")):
                _validate_memory_scope(
                    scope_type=str(changes.get("scope_type", record.scope_type)),
                    visibility=str(changes.get("visibility", record.visibility)),
                    user_id=record.user_id,
                    sensitivity=str(changes.get("sensitivity", record.sensitivity)),
                )
            content_changed = "content" in changes and changes["content"] is not None
            if content_changed:
                next_content = str(changes["content"]).strip()
                next_sensitivity = str(changes.get("sensitivity", record.sensitivity))
                if next_sensitivity != "secret" and contains_sensitive_memory(next_content):
                    raise ValueError("secret-like content cannot be stored as ordinary memory")
            for key, value in changes.items():
                if key == "source_refs":
                    record.source_refs_json = list(value or [])
                elif key == "content" and value is not None:
                    record.content = value.strip()
                    record.normalized_content = normalize_memory_content(record.content)
                    record.dedupe_hash = memory_dedupe_hash(
                        project_id=record.project_id,
                        scope_type=record.scope_type,
                        memory_key=record.memory_key,
                        content=record.content,
                        owner_id=record.user_id,
                    )
                elif key == "category" and value is not None:
                    record.category = value
                elif key == "memory_type" and value is not None:
                    record.memory_type = value
                elif key == "confidence" and value is not None:
                    record.confidence = value
                elif key == "memory_key" and value is not None:
                    record.memory_key = str(value)
                elif key == "scope_type" and value is not None:
                    record.scope_type = str(value)
                elif key == "visibility" and value is not None:
                    record.visibility = str(value)
                elif key == "sensitivity" and value is not None:
                    record.sensitivity = str(value)
                elif key == "expires_at":
                    record.expires_at = value
                elif key == "metadata" and value is not None:
                    record.metadata_json = dict(value)
                elif key == "status" and value is not None:
                    record.status = value
            if content_changed and "status" not in changes:
                record.status = "corrected"
            if any(key in changes for key in ("content", "memory_key", "scope_type")):
                record.dedupe_hash = memory_dedupe_hash(
                    project_id=record.project_id,
                    scope_type=record.scope_type,
                    memory_key=record.memory_key,
                    content=record.content,
                    owner_id=record.user_id,
                )
                record.embedding_json = None
                record.embedding_v2 = None
                record.embedding_status = (
                    "pending" if self.settings.memory_vector_enabled else "disabled"
                )
                record.embedding_model = self.settings.memory_embedding_model or None
                record.embedding_dimension = (
                    self.settings.memory_embedding_dimension
                    if self.settings.memory_vector_enabled
                    else None
                )
            record.version += 1
            record.updated_at = _now()
            if record.status in _READABLE_STATUSES and record.embedding_status == "pending":
                self._enqueue_embedding(session, record)
            session.commit()
            session.refresh(record)
            result = _to_dict(record)
        self._safe_audit(
            action="update",
            project_id=project_id,
            user_id=user_id,
            memory_id=memory_id,
            digest=result.get("dedupe_hash"),
        )
        return result

    def delete(self, memory_id: str, *, project_id: str, user_id: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            record = session.scalar(
                select(MemoryRecord).where(
                    MemoryRecord.id == memory_id,
                    MemoryRecord.project_id == project_id,
                    or_(
                        MemoryRecord.user_id == user_id,
                        and_(
                            MemoryRecord.scope_type == "project",
                            MemoryRecord.visibility == "project",
                        ),
                    ),
                    MemoryRecord.status.in_(_READABLE_STATUSES),
                )
            )
            if not record:
                return None
            record.status = "deleted"
            record.version += 1
            record.embedding_json = None
            record.embedding_v2 = None
            record.embedding_status = "disabled"
            record.updated_at = _now()
            session.commit()
            session.refresh(record)
            result = _to_dict(record)
        self._safe_audit(
            action="delete",
            project_id=project_id,
            user_id=user_id,
            memory_id=memory_id,
            decision="allowed",
        )
        return result

    def recall(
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
        filters: list[Any] = [
            _scope_predicate(
                project_id=project_id,
                user_id=user_id,
                conversation_id=conversation_id,
                enforce_memory_lifecycle=True,
            ),
            MemoryRecord.status.in_(_READABLE_STATUSES),
        ]
        if memory_type:
            filters.append(MemoryRecord.memory_type == memory_type)
        if category:
            filters.append(MemoryRecord.category == category)
        with self.session_factory() as session:
            records = session.scalars(
                select(MemoryRecord).where(*filters).order_by(MemoryRecord.updated_at.desc())
            ).all()
        now = _now()
        ranked = [
            (record, _score(record, query)) for record in records if not _is_expired(record, now)
        ]
        matched = [(record, score) for record, score in ranked if score > 0]
        matched.sort(key=lambda item: (item[1], item[0].updated_at), reverse=True)
        return [_to_dict(record) for record, _ in matched[:limit]], len(matched)

    def snapshot(
        self,
        *,
        project_id: str,
        session_id: str,
        user_id: str,
    ) -> dict[str, Any]:
        filters: list[Any] = [
            _scope_predicate(
                project_id=project_id,
                user_id=user_id,
                conversation_id=session_id,
                enforce_memory_lifecycle=True,
            ),
            MemoryRecord.status.in_(_READABLE_STATUSES),
        ]
        with self.session_factory() as session:
            records = session.scalars(
                select(MemoryRecord).where(*filters).order_by(MemoryRecord.updated_at.desc())
            ).all()
            # Keep the repository usable while an older test/dev database has
            # only the original MemoryRecord table. Production migrations
            # always create conversation_summaries before this query is used.
            summary = None
            bind = session.get_bind()
            if bind is not None and inspect(bind).has_table("conversation_summaries"):
                summary = session.scalar(
                    select(ConversationSummary)
                    .where(
                        ConversationSummary.project_id == project_id,
                        ConversationSummary.conversation_id == session_id,
                        or_(
                            ConversationSummary.user_id == user_id,
                            ConversationSummary.user_id.is_(None),
                        ),
                        ConversationSummary.status == "active",
                    )
                    .order_by(ConversationSummary.version.desc())
                )
        working: list[dict[str, Any]] = []
        session_records: list[dict[str, Any]] = []
        long_term: list[dict[str, Any]] = []
        for record in records:
            item = _to_dict(record)
            if _is_expired(record):
                continue
            if record.memory_type == "working" and record.session_id == session_id:
                working.append(item)
            elif record.memory_type == "session" and record.session_id == session_id:
                session_records.append(item)
            elif record.memory_type == "long_term":
                long_term.append(item)
        return {
            "session_id": session_id,
            "project_id": project_id,
            "working": working,
            "session": session_records,
            "long_term": long_term,
            "summary": self._summary_dict(summary) if summary else None,
            "generated_at": _iso(_now()),
        }

    def upsert_conversation_summary(
        self,
        *,
        project_id: str,
        conversation_id: str,
        user_id: str | None,
        summary: str,
        covered_message_sequence: int,
        source_message_ids: Iterable[str] = (),
    ) -> dict[str, Any]:
        now = _now()
        summary = normalize_memory_content(summary)
        with self.session_factory() as session:
            latest = session.scalar(
                select(ConversationSummary)
                .where(
                    ConversationSummary.project_id == project_id,
                    ConversationSummary.conversation_id == conversation_id,
                    ConversationSummary.status == "active",
                )
                .order_by(ConversationSummary.version.desc())
            )
            if latest is not None and (
                latest.summary == summary
                and latest.covered_message_sequence >= covered_message_sequence
            ):
                return self._summary_dict(latest)
            version = (latest.version + 1) if latest else 1
            row = ConversationSummary(
                id=f"summary_{uuid4().hex}",
                project_id=project_id,
                conversation_id=conversation_id,
                user_id=user_id,
                summary=summary,
                covered_message_sequence=covered_message_sequence,
                version=version,
                status="active",
                source_message_ids_json=list(source_message_ids),
                policy_version=self.settings.memory_policy_version,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            session.commit()
            session.refresh(row)
            return self._summary_dict(row)

    def create_candidate(
        self,
        *,
        project_id: str,
        user_id: str,
        content: str,
        memory_key: str,
        category: str = "fact",
        conversation_id: str | None = None,
        task_id: str | None = None,
        evidence_refs: Iterable[str] = (),
        suggested_scope: str = "user",
        suggested_visibility: str = "private",
        confidence: float | None = None,
        sensitivity: str = "normal",
        extractor_version: str = "rules-v1",
        prompt_version: str | None = None,
    ) -> dict[str, Any]:
        _validate_memory_scope(
            scope_type=suggested_scope,
            visibility=suggested_visibility,
            user_id=user_id,
            sensitivity=sensitivity,
        )
        content = content.strip()
        if contains_sensitive_memory(content) and sensitivity != "secret":
            sensitivity = "secret"
        normalized = normalize_memory_content(content)
        dedupe_hash = memory_dedupe_hash(
            project_id=project_id,
            scope_type=suggested_scope,
            memory_key=memory_key,
            content=content,
            owner_id=user_id,
        )
        now = _now()
        with self.session_factory() as session:
            existing = session.scalar(
                select(MemoryCandidate).where(
                    MemoryCandidate.dedupe_hash == dedupe_hash,
                    MemoryCandidate.status.in_(("pending", "approved")),
                )
            )
            if existing is not None:
                return {
                    "id": existing.id,
                    "status": existing.status,
                    "dedupe_hash": existing.dedupe_hash,
                }
            candidate_status = "blocked" if sensitivity == "secret" else "pending"
            row = MemoryCandidate(
                id=_candidate_id(),
                project_id=project_id,
                conversation_id=conversation_id,
                task_id=task_id,
                user_id=user_id,
                memory_key=memory_key,
                content=content,
                normalized_content=normalized,
                suggested_scope=suggested_scope,
                suggested_visibility=suggested_visibility,
                category=category,
                evidence_refs_json=list(evidence_refs),
                confidence=confidence,
                sensitivity=sensitivity,
                dedupe_hash=dedupe_hash,
                extractor_version=extractor_version,
                prompt_version=prompt_version,
                status=candidate_status,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            session.commit()
            return {
                "id": row.id,
                "project_id": row.project_id,
                "user_id": row.user_id,
                "memory_key": row.memory_key,
                "content": row.content,
                "status": row.status,
                "dedupe_hash": row.dedupe_hash,
            }

    def approve_candidate(
        self,
        candidate_id: str,
        *,
        reviewer_id: str,
        project_id: str,
        scope_type: str | None = None,
        visibility: str | None = None,
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            candidate = session.scalar(
                select(MemoryCandidate).where(
                    MemoryCandidate.id == candidate_id,
                    MemoryCandidate.project_id == project_id,
                    MemoryCandidate.status == "pending",
                )
            )
            if candidate is None:
                return None
            selected_scope = scope_type or candidate.suggested_scope
            selected_visibility = visibility or candidate.suggested_visibility
            _validate_memory_scope(
                scope_type=selected_scope,
                visibility=selected_visibility,
                user_id=candidate.user_id,
                sensitivity=candidate.sensitivity,
            )
            selected_hash = memory_dedupe_hash(
                project_id=candidate.project_id,
                scope_type=selected_scope,
                memory_key=candidate.memory_key,
                content=candidate.content,
                owner_id=candidate.user_id,
            )
            now = _now()
            candidate.status = "approved"
            candidate.reviewed_by = reviewer_id
            candidate.reviewed_at = now
            candidate.updated_at = now
            existing = session.scalar(
                select(MemoryRecord).where(
                    MemoryRecord.project_id == candidate.project_id,
                    MemoryRecord.dedupe_hash == selected_hash,
                    MemoryRecord.status.in_(_READABLE_STATUSES),
                )
            )
            superseded_id = None
            if existing is None:
                conflict_filters: list[Any] = [
                    MemoryRecord.project_id == candidate.project_id,
                    MemoryRecord.scope_type == selected_scope,
                    MemoryRecord.memory_key == candidate.memory_key,
                    MemoryRecord.status.in_(_READABLE_STATUSES),
                    MemoryRecord.dedupe_hash != selected_hash,
                ]
                if selected_scope == "user":
                    conflict_filters.append(MemoryRecord.user_id == candidate.user_id)
                conflict = session.scalar(
                    select(MemoryRecord)
                    .where(*conflict_filters)
                    .order_by(MemoryRecord.updated_at.desc())
                )
                if conflict is not None:
                    superseded_id = conflict.id
                    conflict.status = "deleted"
                    conflict.version += 1
                    conflict.embedding_json = None
                    conflict.embedding_v2 = None
                    conflict.embedding_status = "disabled"
                    conflict.updated_at = now
            if existing is not None:
                existing.source_refs_json = list(
                    dict.fromkeys(
                        [*(existing.source_refs_json or []), *(candidate.evidence_refs_json or [])]
                    )
                )
                existing.last_confirmed_at = now
                existing.updated_at = now
                session.add(
                    MemoryAuditEvent(
                        id=_audit_id(),
                        memory_id=existing.id,
                        candidate_id=candidate.id,
                        project_id=project_id,
                        user_id=reviewer_id,
                        action="candidate.approve.dedupe",
                        decision="allowed",
                        policy_version=self.settings.memory_policy_version,
                        digest=existing.dedupe_hash,
                        created_at=now,
                    )
                )
                session.commit()
                session.refresh(existing)
                metrics_registry.inc(
                    "qcopilot_memory_candidate_review_total", labels={"decision": "approve"}
                )
                return _to_dict(existing)
            record = MemoryRecord(
                id=_memory_id(),
                project_id=candidate.project_id,
                session_id=candidate.conversation_id,
                user_id=candidate.user_id,
                memory_type="long_term"
                if selected_scope != "session"
                else "session",
                category=candidate.category,
                content=candidate.content,
                source_refs_json=list(candidate.evidence_refs_json or []),
                confidence=candidate.confidence,
                version=1,
                status="active",
                scope_type=selected_scope,
                visibility=selected_visibility,
                memory_key=candidate.memory_key,
                normalized_content=candidate.normalized_content,
                confidence_reason=candidate.confidence_reason,
                sensitivity=candidate.sensitivity,
                supersedes_id=superseded_id,
                last_confirmed_at=now,
                dedupe_hash=selected_hash,
                policy_version=self.settings.memory_policy_version,
                embedding_status="pending" if self.settings.memory_vector_enabled else "disabled",
                embedding_model=self.settings.memory_embedding_model or None,
                embedding_dimension=(
                    self.settings.memory_embedding_dimension
                    if self.settings.memory_vector_enabled
                    else None
                ),
                created_at=now,
                updated_at=now,
            )
            session.add(record)
            self._enqueue_embedding(session, record)
            session.add(
                MemoryAuditEvent(
                    id=_audit_id(),
                    memory_id=record.id,
                    candidate_id=candidate.id,
                    project_id=project_id,
                    user_id=reviewer_id,
                    action="candidate.approve",
                    decision="allowed",
                    policy_version=self.settings.memory_policy_version,
                    digest=record.dedupe_hash,
                    created_at=now,
                )
            )
            session.commit()
            session.refresh(record)
            metrics_registry.inc(
                "qcopilot_memory_candidate_review_total", labels={"decision": "approve"}
            )
            return _to_dict(record)

    def _enqueue_embedding(self, session: Session, record: MemoryRecord) -> None:
        if not (self.settings.outbox_enabled and self.settings.memory_vector_enabled):
            return
        OutboxRepository().enqueue(
            session,
            OutboxMessageInput(
                aggregate_type="memory",
                aggregate_id=record.id,
                topic="qcopilot.memory.embed",
                queue=self.settings.celery_default_queue,
                payload={"args": [], "kwargs": {"memory_id": record.id}},
                idempotency_key=(
                    f"memory-embed:{record.id}:{record.version}:"
                    f"{self.settings.memory_embedding_model or self.settings.embedding_model}"
                ),
            ),
        )

    def list_candidates(
        self,
        *,
        project_id: str,
        user_id: str | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        filters: list[Any] = [
            MemoryCandidate.project_id == project_id,
        ]
        if user_id:
            filters.append(
                or_(
                    MemoryCandidate.user_id == user_id,
                    MemoryCandidate.suggested_scope == "project",
                )
            )
        if status:
            filters.append(MemoryCandidate.status == status)
        else:
            filters.append(MemoryCandidate.status == "pending")
        with self.session_factory() as session:
            total = int(
                session.scalar(select(func.count()).select_from(MemoryCandidate).where(*filters))
                or 0
            )
            rows = session.scalars(
                select(MemoryCandidate)
                .where(*filters)
                .order_by(MemoryCandidate.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            ).all()
            return [self._candidate_dict(row) for row in rows], total

    def get_candidate(
        self, candidate_id: str, *, project_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        filters = [
            MemoryCandidate.id == candidate_id,
            MemoryCandidate.project_id == project_id,
        ]
        if user_id:
            filters.append(
                or_(
                    MemoryCandidate.user_id == user_id,
                    MemoryCandidate.suggested_scope == "project",
                )
            )
        with self.session_factory() as session:
            row = session.scalar(select(MemoryCandidate).where(*filters))
            return self._candidate_dict(row) if row else None

    def reject_candidate(
        self,
        candidate_id: str,
        *,
        project_id: str,
        reviewer_id: str,
        reason: str = "rejected_by_user",
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            row = session.scalar(
                select(MemoryCandidate).where(
                    MemoryCandidate.id == candidate_id,
                    MemoryCandidate.project_id == project_id,
                    MemoryCandidate.status == "pending",
                )
            )
            if row is None:
                return None
            now = _now()
            row.status = "rejected"
            row.decision_reason = reason[:500]
            row.reviewed_by = reviewer_id
            row.reviewed_at = now
            row.updated_at = now
            session.add(
                MemoryAuditEvent(
                    id=_audit_id(),
                    candidate_id=row.id,
                    project_id=project_id,
                    user_id=reviewer_id,
                    action="candidate.reject",
                    decision="allowed",
                    policy_version=self.settings.memory_policy_version,
                    digest=row.dedupe_hash,
                    metadata_json={"reason": reason[:500]},
                    created_at=now,
                )
            )
            session.commit()
            session.refresh(row)
            metrics_registry.inc(
                "qcopilot_memory_candidate_review_total", labels={"decision": "reject"}
            )
            return self._candidate_dict(row)

    def audit(
        self,
        *,
        action: str,
        project_id: str,
        user_id: str | None = None,
        memory_id: str | None = None,
        candidate_id: str | None = None,
        task_id: str | None = None,
        conversation_id: str | None = None,
        decision: str = "allowed",
        digest: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        with self.session_factory() as session:
            session.add(
                MemoryAuditEvent(
                    id=_audit_id(),
                    memory_id=memory_id,
                    candidate_id=candidate_id,
                    project_id=project_id,
                    user_id=user_id,
                    task_id=task_id,
                    conversation_id=conversation_id,
                    action=action,
                    decision=decision,
                    policy_version=self.settings.memory_policy_version,
                    digest=digest,
                    metadata_json=dict(metadata or {}),
                    created_at=_now(),
                )
            )
            session.commit()

    def _safe_audit(self, **kwargs: Any) -> None:
        try:
            self.audit(**kwargs)
        except Exception:
            # Development databases can lag the M0 migration. A memory
            # mutation remains durable; production rollout gates require this
            # table and alert on the degraded metric.
            metrics_registry.inc("qcopilot_memory_audit_degraded_total")

    @staticmethod
    def _candidate_dict(row: MemoryCandidate) -> dict[str, Any]:
        return {
            "id": row.id,
            "project_id": row.project_id,
            "conversation_id": row.conversation_id,
            "task_id": row.task_id,
            "user_id": row.user_id,
            "memory_key": row.memory_key,
            "content": row.content,
            "suggested_scope": row.suggested_scope,
            "suggested_visibility": row.suggested_visibility,
            "category": row.category,
            "evidence_refs": [str(item) for item in (row.evidence_refs_json or [])],
            "confidence": row.confidence,
            "confidence_reason": row.confidence_reason,
            "sensitivity": row.sensitivity,
            "dedupe_hash": row.dedupe_hash,
            "extractor_version": row.extractor_version,
            "prompt_version": row.prompt_version,
            "status": row.status,
            "decision_reason": row.decision_reason,
            "reviewed_by": row.reviewed_by,
            "reviewed_at": _iso(row.reviewed_at),
            "created_at": _iso(row.created_at),
            "updated_at": _iso(row.updated_at),
        }

    @staticmethod
    def _summary_dict(row: ConversationSummary) -> dict[str, Any]:
        return {
            "id": row.id,
            "project_id": row.project_id,
            "conversation_id": row.conversation_id,
            "user_id": row.user_id,
            "summary": row.summary,
            "covered_message_sequence": row.covered_message_sequence,
            "version": row.version,
            "status": row.status,
            "source_message_ids": [str(item) for item in (row.source_message_ids_json or [])],
            "created_at": _iso(row.created_at),
            "updated_at": _iso(row.updated_at),
        }


memory_repository = MemoryRepository()
