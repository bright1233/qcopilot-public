from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import MemoryRecord
from app.memory.service import MemoryRepository


def _repository(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'memory.db'}")
    MemoryRecord.__table__.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return MemoryRepository("sqlite://", session_factory=factory)


def test_memory_crud_recall_and_soft_delete_are_durable(tmp_path):
    repository = _repository(tmp_path)
    created = repository.create(
        project_id="project_a",
        session_id="session_a",
        user_id="user_a",
        memory_type="session",
        category="fact",
        content="招远金矿点周边存在断层构造。",
        source_refs=["data.query:result_1"],
        confidence=0.92,
    )
    repository.create(
        project_id="project_a",
        session_id="session_a",
        user_id="user_a",
        memory_type="working",
        category="preference",
        content="报告优先输出 Word 格式。",
        source_refs=[],
        confidence=None,
    )
    repository.create(
        project_id="project_b",
        session_id="session_b",
        user_id="user_a",
        memory_type="long_term",
        category="fact",
        content="其他项目的金矿事实。",
        source_refs=["other"],
        confidence=0.8,
    )

    items, total = repository.recall(
        project_id="project_a",
        user_id="user_a",
        conversation_id="session_a",
        query="断层",
        limit=10,
    )
    assert total == 1
    assert items[0]["id"] == created["id"]
    assert items[0]["source_refs"] == ["data.query:result_1"]

    updated = repository.update(
        created["id"],
        project_id="project_a",
        user_id="user_a",
        changes={"content": "招远金矿点周边存在主要断层构造。"},
    )
    assert updated is not None
    assert updated["version"] == 2
    assert updated["status"] == "corrected"

    deleted = repository.delete(created["id"], project_id="project_a", user_id="user_a")
    assert deleted is not None
    assert deleted["status"] == "deleted"
    items, total = repository.recall(
        project_id="project_a",
        user_id="user_a",
        conversation_id="session_a",
        query="断层",
        limit=10,
    )
    assert items == []
    assert total == 0

    project_a_items, project_a_total = repository.list_records(
        project_id="project_a", user_id="user_a"
    )
    assert project_a_total == 1
    assert project_a_items[0]["status"] == "active"


def test_memory_snapshot_separates_session_and_long_term_memory(tmp_path):
    repository = _repository(tmp_path)
    for memory_type, session_id, content in (
        ("working", "session_a", "本轮正在分析断层"),
        ("session", "session_a", "用户要求输出报告"),
        ("long_term", None, "项目采用 1:50000 地质底图"),
        ("working", "session_other", "不能进入当前快照"),
    ):
        repository.create(
            project_id="project_a",
            session_id=session_id,
            user_id="user_a",
            memory_type=memory_type,
            category="fact",
            content=content,
            source_refs=[],
            confidence=1,
        )

    snapshot = repository.snapshot(
        project_id="project_a", session_id="session_a", user_id="user_a"
    )
    assert len(snapshot["working"]) == 1
    assert len(snapshot["session"]) == 1
    assert len(snapshot["long_term"]) == 1
    assert all(item["session_id"] != "session_other" for item in snapshot["working"])
