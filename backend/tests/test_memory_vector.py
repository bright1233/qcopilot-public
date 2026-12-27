from __future__ import annotations

import asyncio

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.models.project import MemoryRecord
from app.memory.service import MemoryRepository
from app.memory.vector import MemoryVectorService, cosine_similarity


def _repository(tmp_path, settings: Settings):
    engine = create_engine(f"sqlite:///{tmp_path / 'memory-vector.db'}")
    MemoryRecord.__table__.create(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return MemoryRepository("sqlite://", session_factory=factory, settings=settings)


def test_cosine_similarity_is_bounded_and_dimension_safe() -> None:
    assert cosine_similarity([1, 0], [1, 0]) == 1
    assert cosine_similarity([1, 0], [0, 1]) == 0
    assert cosine_similarity([1], [1, 0]) == 0


def test_memory_vector_index_and_scoped_recall(tmp_path) -> None:
    settings = Settings(
        memory_vector_enabled=True,
        memory_embedding_model="mock-memory-v2",
        memory_embedding_dimension=1024,
    )
    repository = _repository(tmp_path, settings)
    visible = repository.create(
        project_id="project_a",
        session_id=None,
        user_id="user_a",
        memory_type="long_term",
        category="preference",
        content="报告默认输出 DOCX 格式",
        source_refs=["message:m1"],
        confidence=0.99,
        memory_key="report.output_format",
    )
    repository.create(
        project_id="project_b",
        session_id=None,
        user_id="user_a",
        memory_type="long_term",
        category="preference",
        content="报告默认输出 DOCX 格式",
        source_refs=["message:m2"],
        confidence=0.99,
        memory_key="report.output_format",
    )
    secret = repository.create(
        project_id="project_a",
        session_id=None,
        user_id="user_a",
        memory_type="long_term",
        category="fact",
        content="secret token value",
        source_refs=["message:m3"],
        confidence=0.99,
        sensitivity="secret",
    )
    unconfirmed = repository.create(
        project_id="project_a",
        session_id=None,
        user_id="user_a",
        memory_type="long_term",
        category="fact",
        content="模型猜测的格式",
        source_refs=[],
        confidence=0.4,
    )
    service = MemoryVectorService(repository, settings=settings)
    indexed = asyncio.run(service.index_record(visible["id"]))
    assert indexed["status"] == "ready"
    asyncio.run(service.index_record(secret["id"]))
    asyncio.run(service.index_record(unconfirmed["id"]))
    rows, total = asyncio.run(
        service.recall(
            project_id="project_a",
            user_id="user_a",
            query="报告默认输出 DOCX 格式",
            limit=5,
        )
    )
    assert total == 1
    assert rows[0]["id"] == visible["id"]
    assert rows[0]["match_method"] == "vector"
