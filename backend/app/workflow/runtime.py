from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.workflow.artifacts import ArtifactStore
from app.workflow.compiler import ExecutableNode, ExecutableWorkflow, Scheduler
from app.workflow.schemas import ArtifactRef, ExecutionEvent, ToolExecutionResult


class WorkflowCancelled(Exception):
    pass


class WorkflowPaused(Exception):
    pass


ProgressCallback = Callable[[str, float, str], Awaitable[None] | None]
ToolHandler = Callable[
    [ExecutableNode, dict[str, Any], dict[str, Any], "ExecutionContext"],
    Awaitable[ToolExecutionResult] | ToolExecutionResult,
]


@dataclass
class ExecutionContext:
    run_id: str
    project_id: str
    task_id: str | None = None
    max_concurrency: int = 2
    progress_callback: ProgressCallback | None = None
    artifact_store: ArtifactStore | None = None
    data_catalog: Any = None
    workflow_id: str = "workflow"
    _cancel_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    _pause_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def request_pause(self) -> None:
        self._pause_event.set()

    def resume(self) -> None:
        self._pause_event.clear()

    async def check_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise WorkflowCancelled("workflow cancellation requested")

    async def wait_if_paused(self) -> None:
        while self._pause_event.is_set():
            await self.check_cancelled()
            await asyncio.sleep(0.05)

    async def report_progress(self, node_id: str, progress: float, message: str = "") -> None:
        await self.check_cancelled()
        if self.progress_callback:
            result = self.progress_callback(node_id, max(0.0, min(100.0, progress)), message)
            if inspect.isawaitable(result):
                await result


@dataclass
class WorkflowExecutionResult:
    status: str
    node_statuses: dict[str, str]
    node_outputs: dict[str, ToolExecutionResult]
    events: list[ExecutionEvent]
    outputs: dict[str, ArtifactRef]
    error: str | None = None


class LocalWorkflowExecutor:
    def __init__(self, handler: ToolHandler, *, max_concurrency: int = 2) -> None:
        self.handler = handler
        self.max_concurrency = max(1, max_concurrency)

    async def execute(
        self,
        workflow: ExecutableWorkflow,
        context: ExecutionContext,
        input_values: dict[str, Any] | None = None,
        *,
        initial_statuses: dict[str, str] | None = None,
        existing_outputs: dict[str, ToolExecutionResult] | None = None,
    ) -> WorkflowExecutionResult:
        scheduler = Scheduler(workflow)
        scheduler.statuses.update(initial_statuses or {})
        outputs: dict[str, ToolExecutionResult] = dict(existing_outputs or {})
        events: list[ExecutionEvent] = []
        input_values = input_values or {}
        events.append(
            ExecutionEvent(event_type="workflow.started", data={"run_id": context.run_id})
        )
        events.extend(
            ExecutionEvent(
                event_type="workflow.node.skipped",
                data={"node_id": node_id, "reason": "disabled"},
            )
            for node_id in workflow.disabled_node_ids
        )
        semaphore = asyncio.Semaphore(min(context.max_concurrency, self.max_concurrency))

        async def run_node(node: ExecutableNode) -> None:
            async with semaphore:
                await context.wait_if_paused()
                await context.check_cancelled()
                scheduler.mark(node.node.id, "running")
                events.append(
                    ExecutionEvent(
                        event_type="workflow.node.started", data={"node_id": node.node.id}
                    )
                )
                params = dict(node.node.params)
                resolved = self._resolve_inputs(node, outputs, input_values)
                max_attempts = node.node.retry_policy.max_attempts
                result: ToolExecutionResult | None = None
                last_error: Exception | None = None
                for attempt in range(1, max_attempts + 1):
                    try:
                        result = self.handler(node, resolved, params, context)
                        if inspect.isawaitable(result):
                            result = await result
                        break
                    except (WorkflowCancelled, WorkflowPaused):
                        raise
                    except Exception as exc:
                        last_error = exc
                        retryable = any(
                            token.lower() in f"{type(exc).__name__} {exc}".lower()
                            for token in node.node.retry_policy.retryable_errors
                        )
                        if not retryable or attempt >= max_attempts:
                            break
                        delay = (
                            node.node.retry_policy.backoff_seconds[attempt - 1]
                            if attempt - 1 < len(node.node.retry_policy.backoff_seconds)
                            else 0
                        )
                        events.append(
                            ExecutionEvent(
                                event_type="workflow.node.retry",
                                data={"node_id": node.node.id, "attempt": attempt, "delay": delay},
                            )
                        )
                        if delay:
                            await asyncio.sleep(delay)
                if result is None:
                    scheduler.mark(node.node.id, "failed")
                    events.append(
                        ExecutionEvent(
                            event_type="workflow.node.failed",
                            data={"node_id": node.node.id, "error": str(last_error)},
                        )
                    )
                    if node.node.continue_on_error:
                        return
                    raise last_error or RuntimeError("node execution failed")
                outputs[node.node.id] = result
                scheduler.mark(node.node.id, "completed" if result.success else "failed")
                events.append(
                    ExecutionEvent(
                        event_type="workflow.node.completed",
                        data={"node_id": node.node.id, "metrics": result.metrics},
                    )
                )

        try:
            while not scheduler.completed():
                await context.wait_if_paused()
                await context.check_cancelled()
                ready = scheduler.ready_nodes()
                if not ready:
                    if scheduler.failed():
                        break
                    pending = [
                        status for status in scheduler.statuses.values() if status == "pending"
                    ]
                    if pending:
                        raise RuntimeError("scheduler made no progress")
                    break
                await asyncio.gather(*(run_node(node) for node in ready))
        except WorkflowCancelled as exc:
            for node_id, status in scheduler.statuses.items():
                if status in {"pending", "ready", "running"}:
                    scheduler.statuses[node_id] = "cancelled"
            events.append(
                ExecutionEvent(event_type="workflow.cancelled", data={"reason": str(exc)})
            )
            return WorkflowExecutionResult(
                "cancelled", scheduler.statuses, outputs, events, {}, str(exc)
            )
        except WorkflowPaused as exc:
            events.append(
                ExecutionEvent(event_type="workflow.waiting_user", data={"reason": str(exc)})
            )
            return WorkflowExecutionResult(
                "waiting_user", scheduler.statuses, outputs, events, {}, str(exc)
            )
        except Exception as exc:
            events.append(ExecutionEvent(event_type="workflow.failed", data={"error": str(exc)}))
            return WorkflowExecutionResult(
                "failed", scheduler.statuses, outputs, events, {}, str(exc)
            )
        status = (
            "failed"
            if scheduler.failed() or any(not output.success for output in outputs.values())
            else "completed"
        )
        event_name = "workflow.completed" if status == "completed" else "workflow.failed"
        events.append(ExecutionEvent(event_type=event_name, data={"run_id": context.run_id}))
        final_outputs = self._collect_outputs(workflow, outputs)
        return WorkflowExecutionResult(status, scheduler.statuses, outputs, events, final_outputs)

    @staticmethod
    def _resolve_inputs(
        node: ExecutableNode,
        outputs: dict[str, ToolExecutionResult],
        input_values: dict[str, Any],
    ) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for binding in node.bindings:
            if binding.source_node_id:
                upstream = outputs.get(binding.source_node_id)
                if upstream and binding.source_port in upstream.outputs:
                    values[binding.input_name] = upstream.outputs[binding.source_port]
                else:
                    values[binding.input_name] = upstream
            elif binding.layer_id:
                values[binding.input_name] = _catalog_key(
                    input_values.get(binding.layer_id, binding.layer_id)
                )
            elif binding.artifact_id:
                values[binding.input_name] = _catalog_key(
                    input_values.get(binding.artifact_id, binding.artifact_id)
                )
            else:
                value = binding.value
                if isinstance(value, dict) and "$workflow_input" in value:
                    name = str(value["$workflow_input"])
                    value = input_values.get(name)
                values[binding.input_name] = value
        return values
    @staticmethod
    def _collect_outputs(
        workflow: ExecutableWorkflow, outputs: dict[str, ToolExecutionResult]
    ) -> dict[str, ArtifactRef]:
        result: dict[str, ArtifactRef] = {}
        for output in workflow.outputs:
            node_result = outputs.get(output["source_node_id"])
            if node_result and output["source_port"] in node_result.outputs:
                result[output["name"]] = node_result.outputs[output["source_port"]]
        return result


def _catalog_key(value: Any) -> Any:
    if isinstance(value, dict) and isinstance(value.get("id"), str):
        return value["id"]
    return value


class WorkflowRuntimeController:
    """In-process control plane; persistence is supplied by WorkflowRun/NodeRun."""

    def __init__(self) -> None:
        self.contexts: dict[str, ExecutionContext] = {}

    def register(self, context: ExecutionContext) -> None:
        self.contexts[context.run_id] = context

    def cancel(self, run_id: str) -> None:
        self.contexts[run_id].request_cancel()

    def pause(self, run_id: str) -> None:
        self.contexts[run_id].request_pause()

    def resume(self, run_id: str) -> None:
        self.contexts[run_id].resume()
