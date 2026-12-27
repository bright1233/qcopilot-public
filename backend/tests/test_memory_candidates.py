from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.models.project import (
    ConversationSummary,
    MemoryAuditEvent,
    MemoryCandidate,
    MemoryRecord,
)
from app.memory.extractor import MemoryCandidateExtractor, extract_explicit_candidates
from app.memory.service import MemoryRepository


def _repository(tmp_path, settings: Settings | None = None):
    engine = create_engine(f"sqlite:///{tmp_path / 'memory-candidates.db'}")
    for model in (MemoryRecord, ConversationSummary, MemoryCandidate, MemoryAuditEvent):
        model.__table__.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return MemoryRepository("sqlite://", session_factory=factory, settings=settings)


def test_rule_extractor_blocks_secrets_and_requires_explicit_language() -> None:
    assert extract_explicit_candidates("请记住 api_key: sk-123456789012345678") == []
    proposals = extract_explicit_candidates("以后报告默认输出 DOCX")
    assert len(proposals) == 1
    assert proposals[0].requires_confirmation is True


def test_candidate_is_idempotent_and_approval_enters_recall(tmp_path) -> None:
    settings = Settings(memory_candidate_enabled=True)
    repository = _repository(tmp_path, settings)
    extractor = MemoryCandidateExtractor(repository, enabled=True)
    first = extractor.extract_and_store(
        message="以后报告默认输出 DOCX",
        project_id="project_a",
        user_id="user_a",
        task_id="task_1",
        evidence_refs=["message:m1"],
    )
    second = extractor.extract_and_store(
        message="以后报告默认输出 DOCX",
        project_id="project_a",
        user_id="user_a",
        task_id="task_1",
        evidence_refs=["message:m1"],
    )
    assert first[0]["id"] == second[0]["id"]
    approved = repository.approve_candidate(
        first[0]["id"], reviewer_id="reviewer", project_id="project_a"
    )
    assert approved is not None
    rows, total = repository.recall(
        project_id="project_a", user_id="user_a", query="DOCX", limit=5
    )
    assert total == 1 and rows[0]["id"] == approved["id"]
    assert repository.recall(project_id="project_b", user_id="user_a", query="DOCX")[1] == 0


def test_expired_record_is_not_recalled(tmp_path) -> None:
    repository = _repository(tmp_path)
    row = repository.create(
        project_id="project_a",
        session_id=None,
        user_id="user_a",
        memory_type="long_term",
        category="fact",
        content="临时规则",
        source_refs=["message:m1"],
        confidence=0.9,
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    assert repository.get(row["id"], project_id="project_a", user_id="user_a") is None
    assert repository.recall(project_id="project_a", user_id="user_a", query="临时")[1] == 0


def test_approved_conflicting_value_replaces_previous_active_value(tmp_path) -> None:
    repository = _repository(tmp_path)
    first = repository.create_candidate(
        project_id="project_a",
        user_id="user_a",
        content="报告默认输出 DOCX",
        memory_key="report.output_format",
        evidence_refs=["message:m1"],
    )
    first_memory = repository.approve_candidate(
        first["id"], reviewer_id="reviewer", project_id="project_a"
    )
    second = repository.create_candidate(
        project_id="project_a",
        user_id="user_a",
        content="报告默认输出 PDF",
        memory_key="report.output_format",
        evidence_refs=["message:m2"],
    )
    second_memory = repository.approve_candidate(
        second["id"], reviewer_id="reviewer", project_id="project_a"
    )
    assert first_memory is not None and second_memory is not None
    assert second_memory["supersedes_id"] == first_memory["id"]
    assert repository.recall(project_id="project_a", user_id="user_a", query="DOCX")[1] == 0
    assert repository.recall(project_id="project_a", user_id="user_a", query="PDF")[1] == 1
