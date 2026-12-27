from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1 import memories
from app.db.models import MemoryRecord
from app.memory.service import MemoryRepository
from app.schemas.models import MemoryCreate, MemoryRecallRequest, MemoryUpdate


def _request():
    return SimpleNamespace(
        state=SimpleNamespace(
            current_user={"id": "user_a", "permissions": ["*"], "role": "系统管理员"}
        )
    )


def _repository(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'memory-api.db'}")
    MemoryRecord.__table__.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return MemoryRepository("sqlite://", session_factory=factory)


async def test_memory_api_contracts_use_current_user_and_project_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(memories, "memory_repository", _repository(tmp_path))
    request = _request()
    created_response = await memories.create_memory(
        MemoryCreate(
            project_id="project_a",
            session_id="session_a",
            memory_type="long_term",
            category="entity",
            content="招远市金矿找矿靶区评价",
            source_refs=["project.metadata:project_a"],
            confidence=0.9,
        ),
        request,
    )
    created = created_response.data
    assert created.project_id == "project_a"
    assert created.user_id == "user_a"

    list_response = await memories.list_memories(
        request, project_id="project_a", memory_type=None, status=None, page=1, page_size=20
    )
    assert list_response.data.total == 1

    recall_response = await memories.recall_memories(
        MemoryRecallRequest(project_id="project_a", query="金矿"), request
    )
    assert recall_response.data.total == 1

    snapshot_response = await memories.get_memory_snapshot(
        "session_a", request, project_id="project_a"
    )
    assert len(snapshot_response.data.long_term) == 1

    updated_response = await memories.update_memory(
        created.id, MemoryUpdate(content="招远市金矿找矿靶区评价（已校正）"), request
    )
    assert updated_response.data.status == "corrected"

    deleted_response = await memories.delete_memory(created.id, request)
    assert deleted_response.data.status == "deleted"
