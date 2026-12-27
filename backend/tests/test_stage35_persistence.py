import pytest

from app.agent.orchestrator import CopilotOrchestrator
from app.llm.gateway import LLMGateway
from app.llm.providers.mock import MockLLMProvider
from app.repositories.mock import MockRepository
from app.schemas.models import ChatRequest


def _test_orchestrator() -> CopilotOrchestrator:
    return CopilotOrchestrator(
        gateway=LLMGateway(providers={"mock": MockLLMProvider()}, fallback_enabled=True)
    )


@pytest.mark.asyncio
async def test_waiting_user_can_resume_after_new_orchestrator_instance() -> None:
    repository = MockRepository()
    first = _test_orchestrator()
    events = [
        event
        async for event in first.stream(
                ChatRequest(
                    project_id="project_001",
                    mode="auto",
                    message="查询金矿床，做缓冲并结合知识库分析",
                    client_context={"_permissions": ["*"]},
                ),
            repository,
        )
    ]
    task_id = next(event.data["task"]["id"] for event in events if event.event == "task.start")
    assert repository.get_task(task_id)["status"] == "waiting_user"
    assert repository.load_agent_run(task_id)

    second = _test_orchestrator()
    resumed = [event async for event in second.resume(task_id, True, repository)]
    assert resumed[-1].event == "task.complete"
    assert repository.get_task(task_id)["status"] == "completed"
    tool_count = len(repository.tool_calls)

    duplicate = [event async for event in second.resume(task_id, True, repository)]
    assert duplicate[-1].data["idempotent"] is True
    assert len(repository.tool_calls) == tool_count


@pytest.mark.asyncio
async def test_memory_task_events_are_strictly_sequential() -> None:
    repository = MockRepository()
    events = [
        event
        async for event in _test_orchestrator().stream(
                ChatRequest(
                    project_id="project_001",
                    mode="query",
                    message="查询胶东地区成矿概率大于0.6的区域",
                    client_context={"_permissions": ["*"]},
                ),
            repository,
        )
    ]
    task_id = events[0].data["task"]["id"]
    persisted = repository.list_events(task_id)
    assert [event["sequence"] for event in persisted] == list(range(1, len(persisted) + 1))
    assert persisted[-1]["event_type"] == "task.complete"
