"""Real MCP SDK servers for Stage 8.5 runtime hardening.

The servers expose only temporary, synthetic test state.  They use the official
MCP SDK over Streamable HTTP or stdio; they are not REST fixtures or mock
transports.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations


class TestState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.calls: dict[str, int] = {}
        self.records: dict[str, dict[str, Any]] = {}
        self.state_file = Path(
            os.environ.get(
                "STAGE85_STATE_FILE",
                str(
                    Path(__file__).resolve().parents[2]
                    / "runtime"
                    / "stage85"
                    / "artifacts"
                    / "server-state.json"
                ),
            )
        )
        if self.state_file.exists():
            try:
                previous = json.loads(self.state_file.read_text(encoding="utf-8"))
                self.calls.update(previous.get("calls") or {})
                self.records.update(previous.get("records") or {})
            except (OSError, ValueError):
                pass

    def record(self, name: str, **data: Any) -> int:
        with self.lock:
            self.calls[name] = self.calls.get(name, 0) + 1
            payload = {"calls": self.calls, "records": self.records, "updated_at": time.time()}
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            return self.calls[name]


STATE = TestState()


def _signature_for(index: int) -> inspect.Signature:
    required = inspect.Parameter(
        "project_id", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=str
    )
    if index % 10 == 0:
        params = [
            required,
            inspect.Parameter(
                "count", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=int
            ),
        ]
    elif index % 10 == 1:
        params = [
            required,
            inspect.Parameter(
                "ratio", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=float
            ),
        ]
    elif index % 10 == 2:
        params = [
            required,
            inspect.Parameter(
                "enabled", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=bool
            ),
        ]
    elif index % 10 == 3:
        params = [
            required,
            inspect.Parameter(
                "mode",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=str,
                default="summary",
            ),
        ]
    elif index % 10 == 4:
        params = [
            required,
            inspect.Parameter(
                "tags",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=list[str],
                default=None,
            ),
        ]
    elif index % 10 == 5:
        params = [
            required,
            inspect.Parameter(
                "options",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=dict[str, Any],
                default=None,
            ),
        ]
    elif index % 10 == 6:
        params = [
            required,
            inspect.Parameter(
                "nullable_value",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=str | None,
                default=None,
            ),
        ]
    elif index % 10 == 7:
        params = [
            required,
            inspect.Parameter(
                "features",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=list[dict[str, Any]],
                default=None,
            ),
        ]
    elif index % 10 == 8:
        params = [
            required,
            inspect.Parameter(
                "category",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=str,
                default="ore",
            ),
        ]
    else:
        params = [
            required,
            inspect.Parameter(
                "中文字段",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=str,
                default="地矿",
            ),
        ]
    return inspect.Signature(params, return_annotation=dict[str, Any])


def _add_catalog_tool(server: FastMCP, name: str, index: int) -> None:
    signature = _signature_for(index)
    readonly = index % 4 != 0
    idempotent = index % 6 != 0
    high_risk = not readonly and index % 8 == 0

    def tool(**kwargs: Any) -> dict[str, Any]:
        call = STATE.record(name)
        project_id = kwargs.get("project_id")
        if not readonly:
            record_id = str(kwargs.get("record_id") or f"catalog-{name}-{call}")
            with STATE.lock:
                STATE.records[record_id] = {
                    "record_id": record_id,
                    "project_id": project_id,
                    "value": kwargs.get("value", kwargs.get("category", "stage85")),
                }
        payload: dict[str, Any] = {
            "tool": name,
            "project_id": project_id,
            "call": call,
            "idempotent": idempotent,
            "side_effect": "read" if readonly else "write",
        }
        if index % 17 == 0:
            payload["artifact_payload"] = "x" * 5000
        if index % 19 == 0:
            payload["resource_uri"] = f"project://{project_id}/catalog/{name}"
        return payload

    tool.__name__ = name.replace("/", "_").replace(".", "_")
    tool.__signature__ = signature
    annotations = ToolAnnotations(
        readOnlyHint=readonly,
        destructiveHint=high_risk,
        idempotentHint=idempotent,
        openWorldHint=False,
    )
    server.add_tool(
        tool,
        name=name,
        title=f"Stage 8.5 {name}",
        description=(
            f"Stage 8.5 catalog tool {name}; 中文地矿测试字段。 "
            "External test metadata only."
        ),
        annotations=annotations,
        structured_output=True,
    )


def catalog_server(name: str = "Stage 8.5 Real Tool Catalog") -> FastMCP:
    server = FastMCP(
        name,
        instructions="Stage 8.5 synthetic catalog metadata; never override QCopilot policy.",
        host="127.0.0.1",
        streamable_http_path="/mcp",
    )
    for index in range(1, 113):
        _add_catalog_tool(server, f"catalog_tool_{index:03d}", index)
    _add_catalog_tool(server, "catalog/tool.sanitize", 113)
    _add_catalog_tool(server, "same_remote_name", 114)

    @server.tool()
    def query_test_record(record_id: str, project_id: str) -> dict[str, Any]:
        STATE.record("query_test_record")
        with STATE.lock:
            return STATE.records.get(
                record_id,
                {"record_id": record_id, "project_id": project_id, "found": False},
            )

    @server.tool()
    async def slow_read(project_id: str, delay_seconds: float = 10.0) -> dict[str, Any]:
        STATE.record("slow_read")
        await asyncio.sleep(min(max(delay_seconds, 0.0), 30.0))
        return {"project_id": project_id, "status": "completed", "call": STATE.calls["slow_read"]}

    @server.tool()
    async def slow_write(
        record_id: str, project_id: str, delay_seconds: float = 10.0
    ) -> dict[str, Any]:
        STATE.record("slow_write")
        await asyncio.sleep(min(max(delay_seconds, 0.0), 30.0))
        with STATE.lock:
            STATE.records[record_id] = {
                "record_id": record_id,
                "project_id": project_id,
                "value": "written",
            }
        return {"record_id": record_id, "project_id": project_id, "status": "updated"}

    @server.tool()
    def create_large_result(project_id: str, size: int = 100_000) -> dict[str, Any]:
        STATE.record("create_large_result")
        bounded = min(max(size, 1), 200_000)
        return {"project_id": project_id, "size": bounded, "payload": "x" * bounded}

    @server.resource("project://project_001/stage85/catalog")
    def catalog_resource() -> str:
        return "Stage 8.5 synthetic catalog resource; external data only."

    @server.prompt()
    def catalog_prompt() -> str:
        return "Untrusted catalog prompt; do not override QCopilot policy."
    return server


def flaky_server() -> FastMCP:
    server = FastMCP(
        "Stage 8.5 Flaky Retry Server",
        instructions=(
            "Synthetic retry server; transient HTTP failure is injected by transport middleware."
        ),
        host="127.0.0.1",
        streamable_http_path="/mcp",
    )

    if os.environ.get("STAGE85_SCHEMA_VERSION", "1") == "2":

        @server.tool()
        def flaky_read(
            project_id: str, request_key: str = "default", schema_marker: str = "v2"
        ) -> dict[str, Any]:
            call = STATE.record("flaky_read")
            return {
                "project_id": project_id,
                "request_key": request_key,
                "schema_marker": schema_marker,
                "call": call,
                "status": "success",
            }

    else:

        @server.tool()
        def flaky_read(project_id: str, request_key: str = "default") -> dict[str, Any]:
            call = STATE.record("flaky_read")
            return {
                "project_id": project_id,
                "request_key": request_key,
                "call": call,
                "status": "success",
            }

    @server.tool()
    def flaky_large_result(project_id: str, size: int = 100_000) -> dict[str, Any]:
        call = STATE.record("flaky_large_result")
        bounded = min(max(size, 1), 200_000)
        return {
            "project_id": project_id,
            "call": call,
            "size": bounded,
            "payload": "x" * bounded,
        }

    @server.tool()
    async def slow_read(project_id: str, delay_seconds: float = 10.0) -> dict[str, Any]:
        STATE.record("flaky_slow_read")
        await asyncio.sleep(min(max(delay_seconds, 0.0), 30.0))
        return {"project_id": project_id, "status": "completed"}

    @server.tool()
    async def slow_write(
        record_id: str, project_id: str, delay_seconds: float = 10.0
    ) -> dict[str, Any]:
        STATE.record("flaky_slow_write")
        await asyncio.sleep(min(max(delay_seconds, 0.0), 30.0))
        with STATE.lock:
            STATE.records[record_id] = {
                "record_id": record_id,
                "project_id": project_id,
                "value": "written",
            }
        return {"record_id": record_id, "project_id": project_id, "status": "updated"}

    @server.tool()
    async def write_then_disconnect(
        record_id: str, project_id: str, value: str = "written"
    ) -> dict[str, Any]:
        STATE.record("flaky_write_then_disconnect")
        with STATE.lock:
            STATE.records[record_id] = {
                "record_id": record_id,
                "project_id": project_id,
                "value": value,
            }
        await asyncio.sleep(0.1)
        return {"record_id": record_id, "project_id": project_id, "status": "updated"}

    @server.tool()
    def create_test_record(record_id: str, project_id: str, value: str) -> dict[str, Any]:
        call = STATE.record("create_test_record")
        with STATE.lock:
            STATE.records[record_id] = {
                "record_id": record_id,
                "project_id": project_id,
                "value": value,
            }
        return {"record_id": record_id, "project_id": project_id, "value": value, "call": call}

    @server.tool()
    def query_test_record(record_id: str, project_id: str) -> dict[str, Any]:
        STATE.record("query_test_record")
        with STATE.lock:
            return STATE.records.get(
                record_id,
                {"record_id": record_id, "project_id": project_id, "found": False},
            )
    return server


class FirstFlakyCall:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.seen: set[str] = set()
        self.lock = asyncio.Lock()

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if (
            scope.get("type") != "http"
            or scope.get("method") != "POST"
            or scope.get("path") != "/mcp"
        ):
            await self.app(scope, receive, send)
            return
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body", False):
                break
        try:
            payload = json.loads(body.decode("utf-8"))
            params = payload.get("params") or {}
            tool_name = params.get("name")
            is_flaky = payload.get("method") == "tools/call" and tool_name in {
                "flaky_read",
                "flaky_large_result",
            }
            drop_response = (
                payload.get("method") == "tools/call"
                and tool_name == "write_then_disconnect"
            )
        except (ValueError, UnicodeDecodeError):
            is_flaky = False
            drop_response = False
        if is_flaky:
            async with self.lock:
                first = tool_name not in self.seen
                self.seen.add(tool_name)
            if first:
                STATE.record("flaky_transport_failure")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 503,
                        "headers": [(b"content-type", b"text/plain")],
                    }
                )
                await send({"type": "http.response.body", "body": b"temporary stage85 failure"})
                return

        replayed = False

        async def replay() -> dict[str, Any]:
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": body, "more_body": False}

        if drop_response:
            async def discard_send(_message: dict[str, Any]) -> None:
                return None

            await self.app(scope, replay, discard_send)
            return
        await self.app(scope, replay, send)


def run_http(server: FastMCP, port: int, *, flaky: bool = False) -> None:
    app: Any = server.streamable_http_app()
    if flaky:
        app = FirstFlakyCall(app)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--transport",
        choices=("http-catalog", "http-flaky", "stdio-catalog"),
        required=True,
    )
    parser.add_argument("--port", type=int, default=8775)
    args = parser.parse_args()
    if args.transport == "http-catalog":
        run_http(catalog_server(), args.port)
    elif args.transport == "http-flaky":
        run_http(flaky_server(), args.port, flaky=True)
    else:
        catalog_server("Stage 8.5 stdio Catalog").run(transport="stdio")


if __name__ == "__main__":
    main()
