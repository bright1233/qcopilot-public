from __future__ import annotations

from app.api.v1.knowledge import knowledge_runtime
from app.core.config import Settings
from app.knowledge.runtime import KnowledgeRuntime
from app.rag.storage import MemoryFileStorage


def test_knowledge_runtime_is_lazy_and_uses_injected_settings() -> None:
    isolated = Settings(_env_file=None, app_name="knowledge-runtime-test")
    runtime = KnowledgeRuntime(isolated)

    assert runtime.settings is isolated
    assert runtime._engine_instance is None
    storage = runtime.storage()
    assert isinstance(storage, MemoryFileStorage)
    assert runtime.storage() is storage
    assert runtime._engine_instance is None


def test_knowledge_router_delegates_infrastructure_composition() -> None:
    assert knowledge_runtime.__class__ is KnowledgeRuntime
