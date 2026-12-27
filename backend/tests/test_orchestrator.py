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
async def test_orchestrator_simple_query_emits_agent_events() -> None:
    repository = MockRepository()
    orchestrator = _test_orchestrator()
    events = [
        event
        async for event in orchestrator.stream(
            ChatRequest(
                project_id="project_001",
                mode="auto",
                message="查询胶东地区成矿概率大于0.6的区域",
                client_context={"_permissions": ["*"]},
            ),
            repository,
        )
    ]
    names = [event.event for event in events]
    assert all(event.envelope is not None for event in events)
    assert all(
        event.envelope is None or event.envelope.sequence == event.sequence for event in events
    )
    assert "router.result" in names
    assert "supervisor.route_decision" in names
    assert "tool.complete" in names
    assert names.index("tool.start") < names.index("tool.complete")
    assert "layer.created" in names
    assert "conversation.updated" in names
    final_events = [event for event in events if event.event == "message.complete"]
    assert final_events and final_events[-1].data["content"]
    assert names[-1] == "task.complete"
    route_event = next(event for event in events if event.event == "supervisor.route_decision")
    assert route_event.data["domain"] == "data_query"
    assert route_event.data["execution_mode"] == "agent_team"
    conversation_id = next(
        event.data["task"]["conversation_id"]
        for event in events
        if event.event == "task.start"
    )
    assert conversation_id
    conversation = repository.get_conversation(conversation_id)
    assert conversation and conversation["title"] != "新对话"
    assert len(repository.list_messages(conversation_id)) == 2


@pytest.mark.asyncio
async def test_orchestrator_complex_plan_waits_and_resumes_same_task() -> None:
    repository = MockRepository()
    orchestrator = _test_orchestrator()
    payload = ChatRequest(
        project_id="project_001",
        mode="auto",
        message="查询金矿床，做缓冲并结合知识库分析",
        client_context={"_permissions": ["*"]},
    )
    waiting = [event async for event in orchestrator.stream(payload, repository)]
    task_id = next(event.data["task"]["id"] for event in waiting if event.event == "task.start")
    assert waiting[-1].event == "user.confirmation.required"
    assert repository.get_task(task_id)["status"] == "waiting_user"

    resumed = [event async for event in orchestrator.resume(task_id, True, repository)]
    assert resumed[-1].event == "task.complete"
    assert repository.get_task(task_id)["status"] == "completed"


@pytest.mark.asyncio
async def test_chat_mode_gis_request_stops_with_mode_guidance() -> None:
    repository = MockRepository()
    orchestrator = _test_orchestrator()
    events = [
        event
        async for event in orchestrator.stream(
            ChatRequest(
                project_id="project_001",
                mode="chat",
                message="对道路建立1公里缓冲并扣除保护区",
                client_context={"_permissions": ["*"]},
            ),
            repository,
        )
    ]
    failure = next(event for event in events if event.event == "task.error")
    assert "工作流规划" in failure.data["task"]["message"]
    task_id = next(event.data["task"]["id"] for event in events if event.event == "task.start")
    assert repository.get_task(task_id)["status"] == "failed"
    assert not any(event.event == "tool.start" for event in events)


@pytest.mark.asyncio
async def test_workflow_mode_generates_real_definition_from_selected_layers() -> None:
    repository = MockRepository()
    orchestrator = _test_orchestrator()
    payload = ChatRequest(
        project_id="project_001",
        mode="workflow",
        message="对断层做2km缓冲",
        selected_layer_ids=["fault-f1"],
        client_context={"_permissions": ["*"]},
    )
    waiting = [event async for event in orchestrator.stream(payload, repository)]
    task_id = next(event.data["task"]["id"] for event in waiting if event.event == "task.start")
    assert waiting[-1].event == "user.confirmation.required"

    resumed = [event async for event in orchestrator.resume(task_id, True, repository)]
    generated = [event for event in resumed if event.event == "workflow.generated"]
    assert generated
    workflow = generated[-1].data["workflow"]
    assert workflow["nodes"]
    assert workflow["nodes"][-1]["tool_name"] == "vector.buffer"
    assert any(
        binding.get("layer_id") == "fault-f1"
        for node in workflow["nodes"]
        for binding in node.get("inputs", {}).values()
        if isinstance(binding, dict)
    )


def test_mock_repository_assistant_message_write_is_idempotent() -> None:
    repository = MockRepository()
    task = repository.create_task("project_001", "chat", "你好")
    first = repository.add_message(
        task["conversation_id"], task["id"], "assistant", "text", "第一次回答"
    )
    second = repository.add_message(
        task["conversation_id"], task["id"], "assistant", "text", "最终回答"
    )
    messages = repository.list_messages(task["conversation_id"])
    assert first["id"] == second["id"]
    assert second["content"] == "最终回答"
    assert len(messages) == 2
