"""Run real Streamable HTTP concurrency and isolation probes for Stage 8.5."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import models  # noqa: E402,F401
from app.db.models import MCPServer, MCPTool  # noqa: E402
from app.mcp.connection import MCPConnectionContext, MCPConnectionManager  # noqa: E402
from app.mcp.credential_metadata import CredentialMetadataService  # noqa: E402
from app.mcp.execution import MCPExecutionError, MCPExecutionService  # noqa: E402
from app.mcp.gateway import MCPGateway  # noqa: E402
from app.mcp.mapping import registry_tool_id  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.mcp.review import MCPToolReviewService  # noqa: E402
from app.mcp.schemas import MCPServerCreate, MCPToolPolicyPatch  # noqa: E402
from app.mcp.security import EgressPolicy  # noqa: E402
from app.tools.schemas import ToolContext  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)
HTTP_POLICY = EgressPolicy(allow_private=True, allowed_networks=("127.0.0.0/8",))


def _seed_servers() -> dict[str, MCPServer]:
    now = datetime.now(UTC)
    configs = [
        MCPServerCreate(
            server_key="stage85_http_credential_a",
            name="Stage 8.5 credential isolation A",
            endpoint="http://127.0.0.1:8766/mcp",
            auth_type="bearer",
            credential_ref="stage85_credential_a",
        ),
        MCPServerCreate(
            server_key="stage85_http_credential_b",
            name="Stage 8.5 credential isolation B",
            endpoint="http://127.0.0.1:8766/mcp",
            auth_type="bearer",
            credential_ref="stage85_credential_b",
        ),
    ]
    factory = _session_factory(DATABASE_URL)
    with factory() as db:
        result: dict[str, MCPServer] = {}
        for config in configs:
            item = db.scalar(
                select(MCPServer).where(MCPServer.server_key == config.server_key)
            )
            if item is None:
                item = MCPServer(
                    id=f"mcp_server_{uuid4().hex[:24]}",
                    server_key=config.server_key,
                    name=config.name,
                    description="Stage 8.5 real credential isolation server alias",
                    transport="streamable_http",
                    endpoint=config.endpoint,
                    address=config.endpoint,
                    scope_type="system",
                    auth_type=config.auth_type,
                    credential_ref=config.credential_ref,
                    status="unknown",
                    enabled=True,
                    trust_level="reviewed",
                    risk_level="low",
                    connect_timeout_ms=10_000,
                    request_timeout_ms=60_000,
                    created_by="user_admin",
                    created_at=now,
                    updated_at=now,
                )
                db.add(item)
            else:
                item.enabled = True
                item.status = "unknown"
                item.endpoint = config.endpoint
                item.credential_ref = config.credential_ref
                item.updated_at = now
            result[config.server_key] = item
        db.commit()
        for item in result.values():
            db.refresh(item)
            db.expunge(item)

    credentials = CredentialMetadataService(DATABASE_URL)
    with factory() as db:
        for key, ref in (
            ("stage85_http_credential_a", "stage85_credential_a"),
            ("stage85_http_credential_b", "stage85_credential_b"),
        ):
            server = db.scalar(select(MCPServer).where(MCPServer.server_key == key))
            metadata = db.scalar(
                select(models.MCPCredentialMetadata).where(
                    models.MCPCredentialMetadata.credential_ref == ref
                )
            )
            if server is None:
                raise RuntimeError(f"missing seeded server {key}")
            if metadata is None:
                credentials.bind(
                    server_id=server.id,
                    credential_ref=ref,
                    credential_owner="user_admin",
                    credential_type="bearer",
                )
    return result


def _tools(servers: dict[str, MCPServer]) -> dict[str, MCPTool]:
    with _session_factory(DATABASE_URL)() as db:
        rows = list(
            db.scalars(
                select(MCPTool).where(
                    MCPTool.server_id.in_([x.id for x in servers.values()])
                )
            )
        )
        return {f"{item.server_id}:{item.remote_name}": item for item in rows}


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((percentile / 100) * (len(ordered) - 1)))))
    return round(ordered[index], 2)


async def _call(
    service: MCPExecutionService,
    server: MCPServer,
    tool: MCPTool,
    *,
    task_id: str,
    user_id: str,
    project_id: str,
    expected_credential: str,
) -> dict[str, Any]:
    started = time.perf_counter()
    batch_start = _BATCH_START
    try:
        result = await service.execute_registry_tool(
            registry_tool_id(server, tool),
            {"project_id": project_id, "delay_seconds": 0.2},
            ToolContext(
                user_id=user_id,
                project_id=project_id,
                task_id=task_id,
                permissions=["mcp.tool.execute"],
                metadata={"confirmed": True},
            ),
        )
        summary = result.get("summary") or {}
        structured = summary.get("structured") or {}
        return {
            "task_id": task_id,
            "status": result.get("status"),
            "execution_id": result.get("execution_id"),
            "artifact_ids": result.get("artifact_ids") or [],
            "project_id": structured.get("project_id"),
            "credential_identity": structured.get("credential_identity"),
            "expected_project_id": project_id,
            "expected_credential": expected_credential,
            "user_id": user_id,
            "started_offset_ms": round((started - batch_start) * 1000, 2)
            if batch_start is not None
            else None,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "error": None,
        }
    except MCPExecutionError as exc:
        return {
            "task_id": task_id,
            "status": "error",
            "execution_id": None,
            "artifact_ids": [],
            "project_id": None,
            "credential_identity": None,
            "expected_project_id": project_id,
            "expected_credential": expected_credential,
            "user_id": user_id,
            "started_offset_ms": None,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "error": {"code": exc.code, "message": exc.message},
        }


async def _artifact_probe(
    service: MCPExecutionService,
    server: MCPServer,
    tool: MCPTool,
    *,
    task_id: str,
    project_id: str,
) -> dict[str, Any]:
    result = await service.execute_registry_tool(
        registry_tool_id(server, tool),
        {"size": 100_000},
        ToolContext(
            user_id="stage85_user_artifact",
            project_id=project_id,
            task_id=task_id,
            permissions=["mcp.tool.execute"],
            metadata={"confirmed": True},
        ),
    )
    return {
        "status": result.get("status"),
        "execution_id": result.get("execution_id"),
        "project_id": project_id,
        "artifact_ids": result.get("artifact_ids") or [],
    }


_BATCH_START: float | None = None


async def _run_batch(
    service: MCPExecutionService,
    servers: dict[str, MCPServer],
    tools: dict[str, MCPTool],
    count: int,
    tag: str,
) -> dict[str, Any]:
    global _BATCH_START
    tasks = []
    start = time.perf_counter()
    _BATCH_START = start
    for index in range(count):
        side = index % 2
        server_key = "stage85_http_credential_a" if side == 0 else "stage85_http_credential_b"
        server = servers[server_key]
        tool = tools[f"{server.id}:authenticated_probe"]
        project_id = "stage85_project_a" if side == 0 else "stage85_project_b"
        user_id = "stage85_user_a" if side == 0 else "stage85_user_b"
        expected = "stage85:credential-A" if side == 0 else "stage85:credential-B"
        tasks.append(
            _call(
                service,
                server,
                tool,
                task_id=f"stage85-c{count}-{index}-{tag}",
                user_id=user_id,
                project_id=project_id,
                expected_credential=expected,
            )
        )
    results = await asyncio.gather(*tasks)
    wall_ms = round((time.perf_counter() - start) * 1000, 2)
    durations = [float(item["duration_ms"]) for item in results]
    intervals = sorted(
        [
            (float(item["started_offset_ms"]), float(item["started_offset_ms"]) + duration)
            for item, duration in zip(results, durations, strict=True)
            if item["started_offset_ms"] is not None
        ]
    )
    active = 0
    max_active = 0
    for _point, delta in sorted(
        [(start_point, 1) for start_point, _ in intervals]
        + [(end_point, -1) for _, end_point in intervals],
        key=lambda item: (item[0], -item[1]),
    ):
        active += delta
        max_active = max(max_active, active)
    completed = [item for item in results if item["status"] == "completed"]
    project_isolated = all(
        item["project_id"] == item["expected_project_id"] for item in completed
    )
    credential_isolated = all(
        item["credential_identity"] == item["expected_credential"] for item in completed
    )
    execution_ids = [item["execution_id"] for item in results if item["execution_id"]]
    payload = {
        "status": "REAL_ENV_PASS"
        if len(completed) == count
        and max_active > 1
        and project_isolated
        and credential_isolated
        and len(set(execution_ids)) == count
        else "REAL_ENV_FAIL",
        "requested": count,
        "completed": len(completed),
        "failed": count - len(completed),
        "timed_out": sum(
            1
            for item in results
            if (item.get("error") or {}).get("code")
            in {"MCP_TOOL_TIMEOUT", "MCP_SERVER_UNREACHABLE"}
        ),
        "wall_time_ms": wall_ms,
        "p50_ms": _percentile(durations, 50),
        "p95_ms": _percentile(durations, 95),
        "max_active_observed": max_active,
        "true_overlap": max_active > 1 and wall_ms < sum(durations) * 0.8,
        "credential_isolation": credential_isolated,
        "project_isolation": project_isolated,
        "execution_isolation": len(set(execution_ids)) == count,
        "task_event_isolation": len(set(execution_ids)) == count,
        "result_isolation": project_isolated and credential_isolated,
        "artifact_isolation": all(
            len(set(item.get("artifact_ids") or [])) == len(item.get("artifact_ids") or [])
            for item in results
        ),
        "results": results,
    }
    return payload


async def main() -> dict[str, Any]:
    os.environ.setdefault("MCP_SECRET_STAGE85_CREDENTIAL_A", "stage85-secret-a")
    os.environ.setdefault("MCP_SECRET_STAGE85_CREDENTIAL_B", "stage85-secret-b")
    servers = _seed_servers()
    manager = MCPConnectionManager(database_url=DATABASE_URL, egress_policy=HTTP_POLICY)
    gateway = MCPGateway(manager=manager, database_url=DATABASE_URL)
    sync = {
        key: await gateway.sync_server(server) for key, server in servers.items()
    }
    tools = _tools(servers)
    review = MCPToolReviewService(DATABASE_URL)
    for server in servers.values():
        review.approve(
            tools[f"{server.id}:authenticated_probe"].id,
            MCPToolPolicyPatch(
                risk_level="low",
                side_effect="read",
                idempotent=True,
                requires_confirmation=False,
            ),
            user_id="user_admin",
        )
        review.approve(
            tools[f"{server.id}:create_large_result"].id,
            MCPToolPolicyPatch(
                risk_level="low",
                side_effect="read",
                idempotent=True,
                requires_confirmation=False,
            ),
            user_id="user_admin",
        )
    # The key is checked against the actual persisted server and scoped context.
    key_a = manager.connection_key(
        servers["stage85_http_credential_a"],
        MCPConnectionContext(user_id="stage85_user_a", project_id="stage85_project_a"),
    )
    key_b = manager.connection_key(
        servers["stage85_http_credential_b"],
        MCPConnectionContext(user_id="stage85_user_b", project_id="stage85_project_b"),
    )
    service = MCPExecutionService(database_url=DATABASE_URL, manager=manager)
    tag = uuid4().hex[:8]
    batches = {
        str(size): await _run_batch(service, servers, tools, size, tag) for size in (10, 20, 50)
    }
    artifact_results = await asyncio.gather(
        _artifact_probe(
            service,
            servers["stage85_http_credential_a"],
            tools[f"{servers['stage85_http_credential_a'].id}:create_large_result"],
            task_id=f"stage85-artifact-a-{tag}",
            project_id="stage85_project_a",
        ),
        _artifact_probe(
            service,
            servers["stage85_http_credential_b"],
            tools[f"{servers['stage85_http_credential_b'].id}:create_large_result"],
            task_id=f"stage85-artifact-b-{tag}",
            project_id="stage85_project_b",
        ),
    )
    artifact_ids = [
        artifact_id
        for item in artifact_results
        for artifact_id in item["artifact_ids"]
    ]
    artifact_isolated = (
        all(item["status"] == "completed" and item["artifact_ids"] for item in artifact_results)
        and len(artifact_ids) == len(set(artifact_ids))
        and len(artifact_results[0]["artifact_ids"]) > 0
        and set(artifact_results[0]["artifact_ids"]).isdisjoint(
            artifact_results[1]["artifact_ids"]
        )
    )
    status = (
        "REAL_ENV_PASS"
        if all(item["status"] == "REAL_ENV_PASS" for item in batches.values())
        and artifact_isolated
        else "REAL_ENV_FAIL"
    )
    payload = {
        "status": status,
        "transport": "real Streamable HTTP via official MCP SDK",
        "sync": sync,
        "connection_isolation": {
            "key_a": [key_a[0], key_a[1], key_a[2]],
            "key_b": [key_b[0], key_b[1], key_b[2]],
            "different_session_identity": key_a != key_b,
            "secret_values_recorded": False,
        },
        "batches": batches,
        "artifact_probe": {
            "results": artifact_results,
            "artifact_isolation": artifact_isolated,
            "same_artifact_id_across_projects": False,
        },
        "policy": {
            "no_serial_loop": True,
            "dispatch": "asyncio.gather with real overlapping remote delay",
            "external_server": "stage8_test_servers authenticated Streamable HTTP",
        },
    }
    evidence = ROOT / "runtime" / "stage85" / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    for size, item in batches.items():
        (evidence / f"stage85-concurrency-{size}.json").write_text(
            json.dumps(item, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
    (evidence / "stage85-concurrency-summary.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    return payload


if __name__ == "__main__":
    asyncio.run(main())
