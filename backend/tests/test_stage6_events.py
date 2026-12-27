from app.workflow.events import MemoryTaskEventSink, WorkflowTaskEventBridge
from app.workflow.schemas import ExecutionEvent


def test_workflow_events_reuse_task_event_sequence_and_reconnect() -> None:
    sink = MemoryTaskEventSink()
    bridge = WorkflowTaskEventBridge(sink.record_event, sink.list_events)
    first = ExecutionEvent(event_type="workflow.started", data={"run_id": "run_1"})
    second = ExecutionEvent(event_type="workflow.node.progress", data={"progress": 50})
    bridge.publish_all("task_1", [first, second])
    assert first.sequence == 1
    assert second.sequence == 2
    assert [item["sequence"] for item in bridge.reconnect("task_1", 1)] == [2]
