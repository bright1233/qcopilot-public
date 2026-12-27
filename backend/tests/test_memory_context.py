from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.models.project import ConversationSummary, MemoryAuditEvent, MemoryRecord
from app.memory.context import MemoryContextLoader
from app.memory.contracts import MemoryPolicy
from app.memory.service import MemoryRepository


def _repository(tmp_path, settings: Settings):
    engine = create_engine(f"sqlite:///{tmp_path / 'memory-context.db'}")
    for model in (MemoryRecord, ConversationSummary, MemoryAuditEvent):
        model.__table__.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return MemoryRepository("sqlite://", session_factory=factory, settings=settings)


def test_context_loader_filters_secret_and_keeps_personal_user_scope(tmp_path) -> None:
    settings = Settings(
        memory_read_enabled=True,
        memory_max_items=5,
        memory_max_tokens=300,
    )
    repository = _repository(tmp_path, settings)
    personal = repository.create(
        project_id="project_a",
        session_id="conversation_a",
        user_id="user_a",
        memory_type="long_term",
        category="preference",
        content="报告默认输出 DOCX",
        source_refs=["message:m1"],
        confidence=0.99,
        memory_key="report.output_format",
        sensitivity="personal",
    )
    repository.create(
        project_id="project_a",
        session_id="conversation_a",
        user_id="user_a",
        memory_type="long_term",
        category="fact",
        content="token=secret-value",
        source_refs=["message:m2"],
        confidence=0.99,
        sensitivity="secret",
    )
    context = MemoryContextLoader(repository, settings=settings).load(
        project_id="project_a",
        user_id="user_a",
        conversation_id="conversation_a",
        query="DOCX",
        permissions=["memory.read"],
    )
    assert context.status == "ready"
    assert [item.reference.memory_id for item in context.items] == [personal["id"]]
    assert context.items[0].reference.sensitivity == "personal"
    valid, digest = MemoryContextLoader(repository, settings=settings).validate_references(
        project_id="project_a",
        user_id="user_a",
        permissions=["memory.read"],
        references=[context.items[0].reference.model_dump(mode="json")],
        context_items=[item.model_dump(mode="json") for item in context.items],
    )
    assert len(valid) == 1 and digest

    repository.delete(personal["id"], project_id="project_a", user_id="user_a")
    valid_after_delete, _ = MemoryContextLoader(repository, settings=settings).validate_references(
        project_id="project_a",
        user_id="user_a",
        permissions=["memory.read"],
        references=[context.items[0].reference.model_dump(mode="json")],
    )
    assert valid_after_delete == []


def test_conversation_summary_is_versioned_and_loaded(tmp_path) -> None:
    settings = Settings(memory_read_enabled=True)
    repository = _repository(tmp_path, settings)
    first = repository.upsert_conversation_summary(
        project_id="project_a",
        conversation_id="conversation_a",
        user_id="user_a",
        summary="已确认报告输出规则",
        covered_message_sequence=2,
        source_message_ids=["m1", "m2"],
    )
    second = repository.upsert_conversation_summary(
        project_id="project_a",
        conversation_id="conversation_a",
        user_id="user_a",
        summary="已确认报告输出规则，并完成数据查询",
        covered_message_sequence=4,
        source_message_ids=["m1", "m2", "m3", "m4"],
    )
    assert first["version"] == 1 and second["version"] == 2
    context = MemoryContextLoader(repository, settings=settings).load(
        project_id="project_a",
        user_id="user_a",
        conversation_id="conversation_a",
        query="报告",
        permissions=["memory.read"],
    )
    assert any(item.reference.memory_key == "conversation.summary" for item in context.items)


def test_shadow_stage_collects_recall_without_prompt_injection(tmp_path) -> None:
    settings = Settings(
        memory_read_enabled=True,
        memory_rollout_stage="shadow",
        memory_rollout_percent=100,
    )
    repository = _repository(tmp_path, settings)
    repository.create(
        project_id="project_a",
        session_id="conversation_a",
        user_id="user_a",
        memory_type="long_term",
        category="preference",
        content="报告默认输出 DOCX",
        source_refs=["message:m1"],
        confidence=0.99,
        memory_key="report.output_format",
    )
    context = MemoryContextLoader(repository, settings=settings).load(
        project_id="project_a",
        user_id="user_a",
        conversation_id="conversation_a",
        query="DOCX",
        permissions=["memory.read"],
    )
    assert context.status == "disabled"
    assert context.reason == "memory_shadow_only"
    assert context.items == []


def test_unconfirmed_memory_and_stale_snapshot_cannot_cross_handoff(tmp_path) -> None:
    settings = Settings(memory_read_enabled=True)
    repository = _repository(tmp_path, settings)
    unconfirmed = repository.create(
        project_id="project_a",
        session_id="conversation_a",
        user_id="user_a",
        memory_type="long_term",
        category="fact",
        content="仅由模型猜测的偏好",
        source_refs=[],
        confidence=0.4,
        memory_key="guessed.preference",
    )
    loader = MemoryContextLoader(repository, settings=settings)
    context = loader.load(
        project_id="project_a",
        user_id="user_a",
        conversation_id="conversation_a",
        query="猜测",
        permissions=["memory.read"],
    )
    assert context.items == []

    # Even if an upstream agent fabricates a reference with the current
    # version/digest, Handoff re-checking applies the authoritative policy.
    raw = repository.get(unconfirmed["id"], project_id="project_a", user_id="user_a")
    assert raw is not None
    digest = loader._to_context_item(
        raw,
        MemoryPolicy(version=settings.memory_policy_version, include_unconfirmed=True),
    )
    assert digest is not None
    reference = digest.reference.model_dump(mode="json")
    valid, _ = loader.validate_references(
        project_id="project_a",
        user_id="user_a",
        permissions=["memory.read"],
        references=[reference],
        context_items=[digest.model_dump(mode="json")],
    )
    assert valid == []

    confirmed = repository.create(
        project_id="project_a",
        session_id="conversation_a",
        user_id="user_a",
        memory_type="long_term",
        category="preference",
        content="报告默认输出 DOCX",
        source_refs=["message:m1"],
        confidence=0.99,
        memory_key="report.output_format",
    )
    item = loader._to_context_item(confirmed, MemoryPolicy(version=settings.memory_policy_version))
    assert item is not None
    repository.delete(confirmed["id"], project_id="project_a", user_id="user_a")
    valid_after_delete, _ = loader.validate_references(
        project_id="project_a",
        user_id="user_a",
        conversation_id="conversation_a",
        permissions=["memory.read"],
        references=[item.reference.model_dump(mode="json")],
        context_items=[item.model_dump(mode="json")],
    )
    assert valid_after_delete == []

    other_session = repository.create(
        project_id="project_a",
        session_id="conversation_b",
        user_id="user_a",
        memory_type="session",
        category="fact",
        content="只属于另一会话的约束",
        source_refs=["message:m2"],
        confidence=0.99,
        memory_key="other.session.rule",
    )
    other_item = loader._to_context_item(other_session, MemoryPolicy(version="memory-policy-v1"))
    assert other_item is not None
    cross_session, _ = loader.validate_references(
        project_id="project_a",
        user_id="user_a",
        conversation_id="conversation_a",
        permissions=["memory.read"],
        references=[other_item.reference.model_dump(mode="json")],
    )
    assert cross_session == []
