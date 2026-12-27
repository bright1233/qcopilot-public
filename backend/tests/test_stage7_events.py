from __future__ import annotations

import asyncio

from app.reporting.events import stream_report_events
from app.reporting.runtime import ReportRuntime
from tests.test_stage7_runtime import FakeRuntimeRepository, _request


class FakeEventSink:
    def __init__(self) -> None:
        self.events: list[dict] = []

    def record(self, report_run_id, event_type, data, task_id=None) -> int:
        sequence = len(self.events) + 1
        self.events.append(
            {
                "sequence": sequence,
                "report_run_id": report_run_id,
                "task_id": task_id,
                "event_type": event_type,
                "data_json": data,
                "created_at": "2026-08-16T00:00:00+00:00",
            }
        )
        return sequence


class FakeEventRepository:
    def __init__(self) -> None:
        self.events = [
            {
                "sequence": 1,
                "report_run_id": "run-1",
                "event_type": "report.created",
                "data_json": {"status": "planning"},
                "created_at": "2026-08-16T00:00:00+00:00",
            },
            {
                "sequence": 2,
                "report_run_id": "run-1",
                "event_type": "report.completed",
                "data_json": {},
                "created_at": "2026-08-16T00:00:01+00:00",
            },
        ]

    def list_events(self, run_id: str, after_sequence: int = 0) -> list[dict]:
        return [
            event
            for event in self.events
            if event["report_run_id"] == run_id and event["sequence"] > after_sequence
        ]


def test_runtime_emits_durable_event_contract() -> None:
    repository = FakeRuntimeRepository()
    events = FakeEventSink()
    runtime = ReportRuntime(repository, events)
    run = runtime.create_run(_request())

    runtime.ready_sections(run.id)
    runtime.mark_section_completed(run.id, "overview")

    assert [item["event_type"] for item in events.events] == [
        "report.created",
        "report.sections.ready",
        "report.section.completed",
    ]
    assert events.events[-1]["data_json"] == {"section_key": "overview"}


def test_report_sse_replays_from_after_sequence_and_stops_at_terminal() -> None:
    repository = FakeEventRepository()

    async def collect() -> list[str]:
        return [
            frame
            async for frame in stream_report_events(
                repository,
                "run-1",
                after_sequence=1,
                terminal=lambda: True,
            )
        ]

    frames = asyncio.run(collect())

    assert len(frames) == 1
    assert frames[0].startswith("id: 2\nevent: report.completed\n")
    assert '"sequence": 2' in frames[0]
