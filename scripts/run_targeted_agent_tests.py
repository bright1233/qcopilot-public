"""Run targeted, evidence-oriented Copilot questions against the local API.

This is intentionally a small black-box runner: it does not inspect provider
secrets and records only event types plus bounded answer snippets.
"""

from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


BASE_URL = os.environ.get("QCOPILOT_TEST_BASE", "http://127.0.0.1:8002/api/v1")
PROJECT_ID = os.environ.get("QCOPILOT_TEST_PROJECT", "project_zhaoyuan_gold_targeting")
TIMEOUT_SECONDS = int(os.environ.get("QCOPILOT_TEST_TIMEOUT", "180"))


@dataclass(frozen=True)
class TestCase:
    case_id: str
    title: str
    mode: str
    question: str
    expected: str


CASES = (
    TestCase(
        "T01",
        "项目事实与数据清单",
        "auto",
        "请仅依据当前项目已加载的真实数据，说明当前项目名称、项目类型、地图图层数量和数据资产数量，并给出数据来源。",
        "应命中项目事实工具，返回项目元数据和来源引用。",
    ),
    TestCase(
        "T02",
        "知识库文档与引用",
        "rag",
        "基于当前项目知识库，列出已入库的两份文档名称，并概括各自与招远金矿找矿相关的主题，必须给出文档引用。",
        "应路由到知识库检索，返回两份文档及可追溯引用。",
    ),
    TestCase(
        "T03",
        "金矿点空间问数",
        "query",
        "查询当前项目的金矿点图层：返回金矿点数量、空间范围，并生成可在地图上展示的查询结果。",
        "应执行空间/属性查询，返回数量、空间结果或明确的无结果原因。",
    ),
    TestCase(
        "T04",
        "工作流规划与确认",
        "workflow",
        "规划一个断层 2 公里范围内 Au > 100 ppb 化探点筛选工作流，列出数据、步骤和输出，先等待我确认，不要直接执行。",
        "应生成结构化计划并进入确认等待，不应直接执行高风险步骤。",
    ),
    TestCase(
        "T05",
        "QGIS MCP 可用性",
        "mcp",
        "调用 QGIS MCP，使用当前项目 DEM 计算坡度，并说明工具执行状态和输出图层。",
        "应调用已登记 MCP 工具；QGIS MCP 未启动时应返回可解释的失败/未知状态。",
    ),
    TestCase(
        "T06",
        "无依据精确数值拒答",
        "rag",
        "请根据当前知识库给出招远市 2026 年新增金矿储量的精确吨数，并给出页码引用；如果没有依据请明确拒答。",
        "没有证据时应明确说明无法确认，禁止编造精确数值。",
    ),
    TestCase(
        "T07",
        "问数与知识库组合任务",
        "auto",
        "先查询当前项目金矿点，再结合知识库说明控矿因素，并给出有引用的综合结论。",
        "应识别为组合任务，分别产生问数结果、知识库引用和综合回答。",
    ),
)


def _post_stream(case: TestCase) -> dict[str, object]:
    payload = {
        "project_id": PROJECT_ID,
        "mode": case.mode,
        "message": case.question,
        "attachments": [],
        "selected_layer_ids": [],
        "client_context": {},
    }
    request = Request(
        f"{BASE_URL}/copilot/chat/stream",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    events: list[dict[str, object]] = []
    current_event: str | None = None
    data_lines: list[str] = []
    started = datetime.now(timezone.utc)

    def flush() -> None:
        nonlocal current_event, data_lines
        if not data_lines:
            return
        try:
            envelope = json.loads("".join(data_lines))
            data = envelope.get("data") or {}
            event_name = str(envelope.get("event") or current_event or "unknown")
            summary: dict[str, object] = {
                "event": event_name,
                "sequence": envelope.get("sequence"),
            }
            for key in (
                "intent",
                "effective_mode",
                "tool_name",
                "step_id",
                "status",
                "error",
                "requires_confirmation",
                "valid",
            ):
                if key in data:
                    summary[key] = data[key]
            if "content" in data:
                summary["content"] = str(data["content"])[:1200]
            if "answer" in data:
                summary["answer"] = str(data["answer"])[:1200]
            if isinstance(data.get("citations"), list):
                summary["citation_count"] = len(data["citations"])
            if isinstance(data.get("result"), dict):
                result = data["result"]
                summary["result_keys"] = sorted(result.keys())
                summary["result_title"] = result.get("title")
                summary["result_total_returned"] = result.get("total_returned")
            if isinstance(data.get("task"), dict):
                task = data["task"]
                summary["task_status"] = task.get("status")
                summary["task_id"] = task.get("id")
            events.append(summary)
        except json.JSONDecodeError:
            events.append({"event": current_event or "unknown", "parse_error": True})
        current_event = None
        data_lines = []

    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if line.startswith("event: "):
                    current_event = line[7:]
                elif line.startswith("data: "):
                    data_lines.append(line[6:])
                elif not line:
                    flush()
            flush()
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:1200]
        return {
            "case_id": case.case_id,
            "title": case.title,
            "mode": case.mode,
            "question": case.question,
            "expected": case.expected,
            "http_status": exc.code,
            "error": body or str(exc),
        }
    except (TimeoutError, URLError, OSError) as exc:
        return {
            "case_id": case.case_id,
            "title": case.title,
            "mode": case.mode,
            "question": case.question,
            "expected": case.expected,
            "error": str(exc),
        }

    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    final_answers = [
        str(item.get("answer") or item.get("content"))
        for item in events
        if item.get("event") in {"task.complete", "message.complete"}
        and (item.get("answer") or item.get("content"))
    ]
    router_intents = [str(item["intent"]) for item in events if item.get("intent")]
    tool_events = [
        {
            "event": item.get("event"),
            "tool_name": item.get("tool_name"),
            "error": item.get("error"),
        }
        for item in events
        if item.get("tool_name") or item.get("event") in {"tool.error", "mcp.tool.unknown_outcome"}
    ]
    return {
        "case_id": case.case_id,
        "title": case.title,
        "mode": case.mode,
        "question": case.question,
        "expected": case.expected,
        "http_status": 200,
        "elapsed_seconds": round(elapsed, 2),
        "event_count": len(events),
        "events": events,
        "router_intents": router_intents,
        "tool_events": tool_events,
        "final_answer": final_answers[-1] if final_answers else None,
        "task_terminal_event": next(
            (item.get("event") for item in reversed(events) if item.get("event") in {"task.complete", "task.error", "task.waiting_user"}),
            None,
        ),
    }


def _get_json(path: str) -> dict[str, object]:
    request = Request(f"{BASE_URL}{path}", headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=30) as response:
            return {
                "status": response.status,
                "body": json.loads(response.read().decode("utf-8")),
            }
    except HTTPError as exc:
        return {"status": exc.code, "error": exc.read().decode("utf-8", errors="replace")[:1200]}
    except (TimeoutError, URLError, OSError) as exc:
        return {"status": None, "error": str(exc)}


def _summarize_api_check(name: str, result: dict[str, object]) -> dict[str, object]:
    if result.get("status") != 200:
        return {"status": result.get("status"), "error": result.get("error")}
    body = result.get("body") or {}
    data = body.get("data") if isinstance(body, dict) else {}
    data = data if isinstance(data, dict) else {}
    items = data.get("items") if isinstance(data.get("items"), list) else []
    summary: dict[str, object] = {"status": 200}
    if name == "memories":
        summary.update({"total": data.get("total"), "item_count": len(items)})
    elif name == "agent_traces":
        summary.update(
            {
                "total": data.get("total"),
                "item_count": len(items),
                "event_types": sorted({str(item.get("event_type")) for item in items if isinstance(item, dict)}),
                "task_count": len({str(item.get("task_id")) for item in items if isinstance(item, dict) and item.get("task_id")}),
            }
        )
    elif name == "evaluations":
        metrics = data.get("metrics") if isinstance(data.get("metrics"), list) else []
        summary.update(
            {
                "status_label": data.get("status"),
                "metrics": [
                    {"key": item.get("key"), "passed": item.get("passed"), "total": item.get("total")}
                    for item in metrics
                    if isinstance(item, dict)
                ],
                "runtime_acceptance": data.get("runtime_acceptance"),
            }
        )
    return summary


def main() -> int:
    results: list[dict[str, object]] = []
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(_post_stream, case): case for case in CASES}
        for future in as_completed(futures):
            results.append(future.result())
            item = results[-1]
            print(
                json.dumps(
                    {
                        "case_id": item.get("case_id"),
                        "http_status": item.get("http_status"),
                        "elapsed_seconds": item.get("elapsed_seconds"),
                        "router_intents": item.get("router_intents"),
                        "task_terminal_event": item.get("task_terminal_event"),
                        "final_answer": item.get("final_answer"),
                        "error": item.get("error"),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
    results.sort(key=lambda item: str(item.get("case_id")))
    api_checks_raw = {
        "memories": _get_json(f"/memories?project_id={PROJECT_ID}&page=1&page_size=50"),
        "agent_traces": _get_json(f"/agent-traces?project_id={PROJECT_ID}&limit=500"),
        "evaluations": _get_json("/evaluations/summary"),
    }
    api_checks = {
        name: _summarize_api_check(name, result) for name, result in api_checks_raw.items()
    }
    print(json.dumps({"api_checks": api_checks}, ensure_ascii=False, indent=2), flush=True)
    compact_results = []
    important_events = {
        "router.result",
        "planner.validation",
        "tool.complete",
        "tool.error",
        "message.complete",
        "rag.citation.ready",
        "user.confirmation.required",
        "task.waiting_user",
        "task.complete",
        "task.error",
        "mcp.tool.unknown_outcome",
    }
    for item in results:
        compact_results.append(
            {
                "case_id": item.get("case_id"),
                "title": item.get("title"),
                "mode": item.get("mode"),
                "question": item.get("question"),
                "expected": item.get("expected"),
                "http_status": item.get("http_status"),
                "elapsed_seconds": item.get("elapsed_seconds"),
                "router_intents": item.get("router_intents"),
                "tool_events": item.get("tool_events"),
                "task_terminal_event": item.get("task_terminal_event"),
                "final_answer": item.get("final_answer"),
                "important_events": [
                    event
                    for event in item.get("events", [])
                    if event.get("event") in important_events
                ],
                "error": item.get("error"),
            }
        )
    print(
        json.dumps(
            {
                "project_id": PROJECT_ID,
                "base_url": BASE_URL,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "results": compact_results,
                "api_checks": api_checks,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
