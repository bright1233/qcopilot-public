from __future__ import annotations

import asyncio
import base64
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from jsonschema import Draft202012Validator
from sqlalchemy import func, select

from app.core.config import Settings, get_settings
from app.core.exceptions import PermissionDeniedError
from app.db.models import (
    MCPEvent,
    MCPExecution,
    MCPExecutionAttempt,
    MCPServer,
    MCPTool,
    MCPToolBinding,
)
from app.mcp.authorization import has_mcp_permission
from app.mcp.connection import MCPConnectionContext, MCPConnectionError, MCPConnectionManager
from app.mcp.registry import _scope_visible, _session_factory
from app.mcp.security import params_hash, redact
from app.tools.schemas import ToolContext
from app.workflow.artifacts import ArtifactStore


class MCPExecutionError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _now() -> datetime:
    return datetime.now(UTC)


def _artifact_store(config: Settings | None = None) -> ArtifactStore:
    runtime_settings = config or get_settings()
    root = (
        Path(runtime_settings.workflow_artifact_root)
        if runtime_settings.workflow_artifact_root
        else Path(__file__).resolve().parents[3] / "runtime" / "mcp-artifacts"
    )
    return ArtifactStore(root)


class MCPExecutionService:
    def __init__(
        self,
        *,
        database_url: str | None = None,
        manager: MCPConnectionManager | None = None,
        result_limit_bytes: int = 64 * 1024,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.session_factory = _session_factory(database_url, settings=self.settings)
        self.manager = manager or MCPConnectionManager(
            database_url=database_url, settings=self.settings
        )
        self.result_limit_bytes = result_limit_bytes

    def _lookup(self, db, tool_registry_id: str, *, context: ToolContext):
        row = db.execute(
            select(MCPServer, MCPTool, MCPToolBinding)
            .join(MCPTool, MCPTool.server_id == MCPServer.id)
            .join(MCPToolBinding, MCPToolBinding.mcp_tool_id == MCPTool.id)
            .where(MCPToolBinding.tool_registry_id == tool_registry_id)
        ).first()
        if row is None:
            raise MCPExecutionError("MCP_TOOL_DISABLED", "MCP tool mapping is unavailable")
        server, _, _ = row
        if not _scope_visible(
            server,
            user_id=context.user_id or "",
            permissions=context.permissions,
            organization_id=context.metadata.get("organization_id"),
            project_id=context.project_id,
        ):
            raise MCPExecutionError(
                "MCP_PERMISSION_DENIED", "MCP tool project or organization scope denied"
            )
        return row

    @staticmethod
    def _validate_params(tool: MCPTool, params: dict[str, Any]) -> None:
        validator = Draft202012Validator(tool.input_schema_json or {})
        errors = sorted(validator.iter_errors(params), key=lambda error: list(error.path))
        if errors:
            raise MCPExecutionError("MCP_INPUT_INVALID", "MCP tool input does not match schema")

    @staticmethod
    def _summary_from_result(result: Any) -> tuple[dict[str, Any], list[tuple[str, bytes, str]]]:
        raw = result.model_dump(mode="json", by_alias=True)
        content = raw.get("content") or []
        text_parts: list[str] = []
        binaries: list[tuple[str, bytes, str]] = []
        for item in content:
            kind = item.get("type") if isinstance(item, dict) else None
            if kind == "text":
                text_parts.append(str(item.get("text") or ""))
            elif kind == "image" and item.get("data"):
                try:
                    binaries.append(
                        ("image", base64.b64decode(item["data"]), item.get("mimeType", "bin"))
                    )
                except (ValueError, TypeError):
                    text_parts.append("[invalid external image]")
            elif kind == "resource":
                text_parts.append("[external resource]")
        summary = {
            "is_error": bool(raw.get("isError", False)),
            "text": "\n".join(text_parts)[:4000],
            "structured": raw.get("structuredContent"),
            "content_count": len(content),
        }
        return summary, binaries

    def _event(
        self,
        db,
        *,
        execution_id: str,
        server_id: str,
        tool_id: str,
        event_type: str,
        data: dict,
    ) -> None:
        db.flush()
        current = db.scalar(
            select(func.max(MCPEvent.sequence)).where(MCPEvent.execution_id == execution_id)
        )
        db.add(
            MCPEvent(
                id=f"mcp_event_{uuid4().hex[:24]}",
                execution_id=execution_id,
                server_id=server_id,
                mcp_tool_id=tool_id,
                sequence=int(current or 0) + 1,
                event_type=event_type,
                data_json=redact(data),
                created_at=_now(),
            )
        )

    def _cancel_requested(self, execution_id: str) -> bool:
        with self.session_factory() as db:
            execution = db.get(MCPExecution, execution_id)
            return bool(
                execution and (execution.cancel_requested or execution.status == "cancelled")
            )

    def _attempt(self, db, execution: MCPExecution, attempt: int) -> MCPExecutionAttempt:
        current = db.scalar(
            select(MCPExecutionAttempt).where(
                MCPExecutionAttempt.execution_id == execution.id,
                MCPExecutionAttempt.attempt == attempt,
            )
        )
        if current is None:
            current = MCPExecutionAttempt(
                id=f"mcp_attempt_{uuid4().hex[:24]}",
                execution_id=execution.id,
                attempt=attempt,
                status="running",
                started_at=_now(),
            )
            db.add(current)
        return current

    def cancel(
        self,
        execution_id: str,
        *,
        actor_id: str,
        permissions=(),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        with self.session_factory() as db:
            execution = db.get(MCPExecution, execution_id)
            if execution is None:
                raise MCPExecutionError("MCP_EXECUTION_NOT_FOUND", "MCP execution was not found")
            if (
                execution.user_id not in {None, actor_id}
                and not has_mcp_permission(permissions, "mcp.manage")
            ):
                raise PermissionDeniedError("MCP execution cancellation is outside actor scope")
            if (
                execution.organization_id
                and execution.organization_id != organization_id
                and not has_mcp_permission(permissions, "*")
            ):
                raise PermissionDeniedError("MCP execution organization scope denied")
            if (
                execution.project_id
                and execution.project_id != project_id
                and not has_mcp_permission(permissions, "*")
            ):
                raise PermissionDeniedError("MCP execution project scope denied")
            if execution.status in {"completed", "failed", "unknown_outcome", "cancelled"}:
                return {
                    "execution_id": execution.id,
                    "status": execution.status,
                    "cancel_requested": execution.cancel_requested,
                }
            execution.cancel_requested = True
            if execution.status in {"pending", "waiting_user"}:
                execution.status = "cancelled"
                execution.error_code = "MCP_CANCELLED"
                execution.error_message = "MCP cancellation requested before remote execution."
                execution.completed_at = _now()
                execution.updated_at = _now()
            self._event(
                db,
                execution_id=execution.id,
                server_id=execution.server_id,
                tool_id=execution.mcp_tool_id,
                event_type="mcp.tool.cancel_requested",
                data={"actor_id": actor_id, "status": execution.status},
            )
            db.commit()
            return {
                "execution_id": execution.id,
                "status": execution.status,
                "cancel_requested": True,
            }

    def _cached_result(self, execution: MCPExecution) -> dict[str, Any] | None:
        if execution.status == "completed":
            return {
                "status": execution.status,
                "execution_id": execution.id,
                "summary": execution.result_summary_json,
                "artifact_ids": execution.artifact_ids_json or [],
            }
        if execution.status == "waiting_user":
            return {
                "status": execution.status,
                "execution_id": execution.id,
                "confirmation": execution.policy_snapshot_json,
            }
        return None

    async def _call_with_cancellation(
        self, session, tool_name: str, params: dict[str, Any], execution_id: str
    ):
        call = asyncio.create_task(session.call_tool(tool_name, arguments=params))
        try:
            while not call.done():
                await asyncio.wait({call}, timeout=0.1)
                if self._cancel_requested(execution_id):
                    call.cancel()
                    await asyncio.gather(call, return_exceptions=True)
                    raise asyncio.CancelledError
            return await call
        finally:
            if not call.done():
                call.cancel()
    @staticmethod
    def _retryable_transport(exc: BaseException) -> bool:
        if isinstance(exc, TimeoutError):
            return True
        if isinstance(exc, MCPConnectionError):
            return exc.code in {
                "MCP_SERVER_UNREACHABLE",
                "MCP_RATE_LIMITED",
                "MCP_HTTP_5XX",
            }
        return False

    async def execute_registry_tool(
        self,
        tool_registry_id: str,
        params: dict[str, Any],
        context: ToolContext,
    ) -> dict[str, Any]:
        if not has_mcp_permission(context.permissions, "mcp.tool.execute"):
            raise MCPExecutionError(
                "MCP_PERMISSION_DENIED", "MCP tool execute permission is required"
            )
        if not context.project_id:
            raise MCPExecutionError("MCP_PERMISSION_DENIED", "MCP execution requires project scope")
        with self.session_factory() as db:
            server, tool, binding = self._lookup(db, tool_registry_id, context=context)
            if not server.enabled or server.status in {"disabled", "schema_changed"}:
                raise MCPExecutionError("MCP_SERVER_UNREACHABLE", "MCP server is not enabled")
            if tool.review_status == "schema_changed" or (
                binding.schema_fingerprint != tool.schema_fingerprint
            ):
                raise MCPExecutionError(
                    "MCP_SCHEMA_CHANGED",
                    "MCP tool schema changed after the last approval; review is required.",
                )
            if (
                not binding.enabled
                or not tool.enabled
                or tool.review_status != "approved"
                or binding.schema_fingerprint != tool.schema_fingerprint
            ):
                raise MCPExecutionError(
                    "MCP_TOOL_DISABLED", "MCP tool is not approved for execution"
                )
            confirmation_id = context.metadata.get("confirmation_id")
            frozen_execution = None
            if context.metadata.get("confirmed", False) and confirmation_id:
                frozen = db.get(MCPExecution, str(confirmation_id))
                if (
                    frozen is None
                    or frozen.status != "waiting_user"
                    or frozen.tool_registry_id != tool_registry_id
                    or frozen.schema_fingerprint != tool.schema_fingerprint
                ):
                    raise MCPExecutionError(
                        "MCP_PERMISSION_DENIED", "MCP confirmation snapshot is invalid"
                    )
                params = dict((frozen.request_summary_json or {}).get("params") or {})
                if "***REDACTED***" in json.dumps(params, ensure_ascii=False):
                    raise MCPExecutionError(
                        "MCP_INPUT_INVALID",
                        "Confirmed MCP parameters contain a non-recoverable secret",
                    )
                frozen.status = "confirmed"
                frozen.updated_at = _now()
                frozen_execution = frozen
            self._validate_params(tool, params)
            sanitized = redact(params)
            policy = {
                "server_id": server.id,
                "tool_id": tool.id,
                "tool_registry_id": tool_registry_id,
                "schema_fingerprint": tool.schema_fingerprint,
                "risk_level": binding.risk_level,
                "side_effect": binding.side_effect,
                "idempotent": binding.idempotent,
                "sanitized_params": sanitized,
            }
            confirmed = bool(context.metadata.get("confirmed", False))
            existing = frozen_execution or db.scalar(
                select(MCPExecution)
                .where(
                    MCPExecution.task_id == context.task_id,
                    MCPExecution.tool_registry_id == tool_registry_id,
                )
                .order_by(MCPExecution.created_at.desc())
            )
            if existing is not None:
                if existing.status == "completed":
                    cached = self._cached_result(existing)
                    if cached is not None:
                        return cached
                if existing.status == "waiting_user" and not confirmed:
                    cached = self._cached_result(existing)
                    if cached is not None:
                        return cached
                if existing.status == "cancelled":
                    raise MCPExecutionError("MCP_CANCELLED", "MCP execution was cancelled")
                if existing.status == "unknown_outcome":
                    raise MCPExecutionError(
                        "MCP_UNKNOWN_OUTCOME",
                        "External operation may have completed; manual reconciliation is required.",
                    )
                if existing.status == "running":
                    current_attempt = db.scalar(
                        select(MCPExecutionAttempt).where(
                            MCPExecutionAttempt.execution_id == existing.id,
                            MCPExecutionAttempt.attempt == existing.attempt,
                        )
                    )
                    if current_attempt is not None and current_attempt.request_sent:
                        if not binding.idempotent:
                            existing.status = "unknown_outcome"
                            existing.error_code = "MCP_UNKNOWN_OUTCOME"
                            existing.error_message = (
                                "Worker recovery cannot confirm whether the external "
                                "write completed."
                            )
                            existing.completed_at = _now()
                            existing.updated_at = _now()
                            current_attempt.status = "unknown_outcome"
                            current_attempt.error_code = existing.error_code
                            current_attempt.error_message = existing.error_message
                            current_attempt.completed_at = _now()
                            self._event(
                                db,
                                execution_id=existing.id,
                                server_id=server.id,
                                tool_id=tool.id,
                                event_type="mcp.tool.unknown_outcome",
                                data={"recovery": "worker_restart"},
                            )
                            db.commit()
                            raise MCPExecutionError(
                                "MCP_UNKNOWN_OUTCOME", existing.error_message
                            )
                        existing.attempt += 1
                        existing.retry_count += 1
                        existing.status = "pending"
                        existing.updated_at = _now()
                        current_attempt.status = "recovered"
                        current_attempt.completed_at = _now()
                        self._event(
                            db,
                            execution_id=existing.id,
                            server_id=server.id,
                            tool_id=tool.id,
                            event_type="mcp.tool.recovered",
                            data={"recovery": "worker_restart", "attempt": existing.attempt},
                        )
            execution = existing or MCPExecution(
                id=f"mcp_execution_{uuid4().hex[:24]}",
                task_id=context.task_id,
                conversation_id=context.conversation_id,
                user_id=context.user_id,
                organization_id=(
                    str(context.metadata["organization_id"])
                    if context.metadata.get("organization_id")
                    else None
                ),
                project_id=context.project_id,
                server_id=server.id,
                mcp_tool_id=tool.id,
                tool_registry_id=tool_registry_id,
                schema_fingerprint=tool.schema_fingerprint,
                status="pending",
                attempt=1,
                retry_count=0,
                cancel_requested=False,
                confirmation_id=confirmation_id,
                server_config_version=server.updated_at.isoformat() if server.updated_at else None,
                policy_snapshot_json=policy,
                params_hash=params_hash(params),
                request_summary_json={"params": sanitized},
                created_at=_now(),
                updated_at=_now(),
            )
            if existing is not None and confirmed:
                execution.status = "confirmed"
                execution.cancel_requested = False
                execution.updated_at = _now()
            mandatory = binding.confirmation_policy == "mandatory" or binding.risk_level in {
                "high",
                "critical",
            }
            if mandatory and not confirmed:
                execution.status = "waiting_user"
                if existing is None:
                    db.add(execution)
                self._event(
                    db,
                    execution_id=execution.id,
                    server_id=server.id,
                    tool_id=tool.id,
                    event_type="mcp.tool.waiting_confirmation",
                    data={"policy": policy},
                )
                db.commit()
                return {
                    "status": "waiting_user",
                    "execution_id": execution.id,
                    "confirmation": policy,
                }
            if context.metadata.get("mcp_prepare_only"):
                execution.status = "pending"
                execution.started_at = None
                execution.updated_at = _now()
                if existing is None:
                    db.add(execution)
                self._event(
                    db,
                    execution_id=execution.id,
                    server_id=server.id,
                    tool_id=tool.id,
                    event_type="mcp.tool.queued",
                    data={"policy": policy},
                )
                db.commit()
                return {"status": "queued", "execution_id": execution.id, "confirmation": policy}
            if existing is None:
                db.add(execution)
            execution.status = "running"
            execution.started_at = execution.started_at or _now()
            execution.updated_at = _now()
            attempt_record = self._attempt(db, execution, execution.attempt)
            self._event(
                db,
                execution_id=execution.id,
                server_id=server.id,
                tool_id=tool.id,
                event_type="mcp.tool.started",
                data={"policy": policy, "attempt": execution.attempt},
            )
            db.commit()
            db.refresh(execution)

            started = time.perf_counter()
            request_sent = False
            try:
                raw_result = None
                max_attempts = 1
                if binding.idempotent:
                    max_attempts = max(1, min(self.settings.mcp_retry_max_attempts, 5))
                first_attempt = execution.attempt or 1
                for attempt in range(first_attempt, max_attempts + 1):
                    execution.attempt = attempt
                    execution.retry_count = max(0, attempt - 1)
                    attempt_record = self._attempt(db, execution, attempt)
                    if attempt > 1:
                        with self.session_factory() as check_db:
                            current_tool, current_binding = check_db.execute(
                                select(MCPTool, MCPToolBinding)
                                .join(
                                    MCPToolBinding,
                                    MCPToolBinding.mcp_tool_id == MCPTool.id,
                                )
                                .where(
                                    MCPTool.id == tool.id,
                                    MCPToolBinding.mcp_tool_id == tool.id,
                                )
                            ).one()
                        if (
                            current_tool.review_status == "schema_changed"
                            or current_tool.schema_fingerprint != execution.schema_fingerprint
                            or not current_binding.enabled
                            or current_binding.schema_fingerprint != execution.schema_fingerprint
                        ):
                            execution.status = "failed"
                            execution.error_code = "MCP_SCHEMA_CHANGED"
                            execution.error_message = (
                                "MCP tool schema changed during retry; execution is blocked."
                            )
                            attempt_record.status = "blocked"
                            attempt_record.error_code = execution.error_code
                            attempt_record.error_message = execution.error_message
                            attempt_record.completed_at = _now()
                            execution.completed_at = _now()
                            execution.updated_at = _now()
                            self._event(
                                db,
                                execution_id=execution.id,
                                server_id=server.id,
                                tool_id=tool.id,
                                event_type="mcp.tool.schema_changed",
                                data={"during": "retry", "attempt": attempt},
                            )
                            db.commit()
                            raise MCPExecutionError(
                                execution.error_code, execution.error_message
                            )
                        if self._cancel_requested(execution.id):
                            raise asyncio.CancelledError
                        self._event(
                            db,
                            execution_id=execution.id,
                            server_id=server.id,
                            tool_id=tool.id,
                            event_type="mcp.tool.retrying",
                            data={"attempt": attempt},
                        )
                        db.commit()
                    try:
                        async with asyncio.timeout(server.request_timeout_ms / 1000):
                            async with self.manager.open(
                                server,
                                context=MCPConnectionContext(
                                    user_id=context.user_id or "",
                                    project_id=context.project_id,
                                    direct_stdio_worker=bool(
                                        context.metadata.get("mcp_direct_stdio_worker", False)
                                    ),
                                ),
                            ) as (session, _initialize):
                                request_sent = True
                                attempt_record.request_sent = True
                                execution.updated_at = _now()
                                db.commit()
                                raw_result = await self._call_with_cancellation(
                                    session,
                                    tool.remote_name,
                                    params,
                                    execution.id,
                                )
                        if self._cancel_requested(execution.id):
                            raise asyncio.CancelledError
                        attempt_record.status = "completed"
                        attempt_record.completed_at = _now()
                        break
                    except (MCPConnectionError, TimeoutError) as exc:
                        attempt_record.status = "transient_failed"
                        attempt_record.error_code = getattr(exc, "code", "MCP_TOOL_TIMEOUT")
                        attempt_record.error_message = getattr(
                            exc, "message", "MCP transport failed"
                        )
                        attempt_record.completed_at = _now()
                        if (
                            attempt >= max_attempts
                            or not binding.idempotent
                            or not self._retryable_transport(exc)
                        ):
                            raise
                        execution.retry_count = attempt
                        execution.updated_at = _now()
                        await asyncio.sleep(
                            min(5.0, self.settings.mcp_retry_delay_seconds * attempt)
                        )
                        if self._cancel_requested(execution.id):
                            raise asyncio.CancelledError from exc
                        db.commit()
                if raw_result is None:
                    raise MCPExecutionError(
                        "MCP_SERVER_UNREACHABLE", "MCP tool returned no result"
                    )
                summary, binaries = self._summary_from_result(raw_result)
                summary["source_ref"] = {
                    "source_type": "external_mcp",
                    "server_id": server.id,
                    "tool_id": tool.id,
                    "execution_id": execution.id,
                    "timestamp": _now().isoformat(),
                }
                artifact_ids: list[str] = []
                serialized = json.dumps(summary, ensure_ascii=False).encode("utf-8")
                store = _artifact_store(self.settings)
                for kind, content, mime_type in binaries:
                    artifact = store.put_bytes(
                        content,
                        project_id=context.project_id,
                        workflow_run_id=f"mcp_{execution.id}",
                        node_run_id=f"mcp_tool_{tool.id}",
                        artifact_type=kind,
                        file_format=mime_type.split("/")[-1],
                        temporary=True,
                        provenance={
                            "source": "mcp",
                            "server_id": server.id,
                            "tool_id": tool.id,
                            "execution_id": execution.id,
                        },
                    )
                    artifact_ids.append(artifact.ref.id)
                if len(serialized) > self.result_limit_bytes:
                    artifact = store.put_bytes(
                        serialized,
                        project_id=context.project_id,
                        workflow_run_id=f"mcp_{execution.id}",
                        node_run_id=f"mcp_tool_{tool.id}",
                        artifact_type="mcp_result",
                        file_format="json",
                        temporary=True,
                        provenance={
                            "source": "mcp",
                            "server_id": server.id,
                            "tool_id": tool.id,
                            "execution_id": execution.id,
                        },
                    )
                    artifact_ids.append(artifact.ref.id)
                    summary = {
                        "is_error": summary.get("is_error", False),
                        "text": "External MCP result stored as managed Artifact.",
                        "structured": None,
                        "content_count": summary.get("content_count", 0),
                    }
                attempt_record.artifact_ids_json = artifact_ids
                attempt_record.status = "completed"
                attempt_record.completed_at = _now()
                execution.status = "failed" if summary.get("is_error") else "completed"
                execution.result_summary_json = redact(summary)
                execution.artifact_ids_json = artifact_ids
                execution.duration_ms = round((time.perf_counter() - started) * 1000)
                execution.completed_at = _now()
                execution.updated_at = _now()
                self._event(
                    db,
                    execution_id=execution.id,
                    server_id=server.id,
                    tool_id=tool.id,
                    event_type=(
                        "mcp.tool.failed" if summary.get("is_error") else "mcp.tool.completed"
                    ),
                    data={"summary": summary, "artifact_ids": artifact_ids},
                )
                db.commit()
                return {
                    "status": execution.status,
                    "execution_id": execution.id,
                    "summary": summary,
                    "artifact_ids": artifact_ids,
                }
            except TimeoutError as exc:
                execution.status = (
                    "unknown_outcome" if request_sent and not binding.idempotent else "failed"
                )
                execution.error_code = (
                    "MCP_UNKNOWN_OUTCOME"
                    if execution.status == "unknown_outcome"
                    else "MCP_TOOL_TIMEOUT"
                )
                execution.error_message = (
                    "External operation may have completed; manual reconciliation is required."
                    if execution.status == "unknown_outcome"
                    else "MCP tool request timed out."
                )
                attempt_record.status = execution.status
                attempt_record.error_code = execution.error_code
                attempt_record.error_message = execution.error_message
                attempt_record.completed_at = _now()
                execution.duration_ms = round((time.perf_counter() - started) * 1000)
                execution.completed_at = _now()
                execution.updated_at = _now()
                self._event(
                    db,
                    execution_id=execution.id,
                    server_id=server.id,
                    tool_id=tool.id,
                    event_type=(
                        "mcp.tool.unknown_outcome"
                        if execution.status == "unknown_outcome"
                        else "mcp.tool.failed"
                    ),
                    data={"error_code": execution.error_code},
                )
                db.commit()
                raise MCPExecutionError(execution.error_code, execution.error_message) from exc
            except MCPConnectionError as exc:
                execution.status = (
                    "unknown_outcome" if request_sent and not binding.idempotent else "failed"
                )
                execution.error_code = (
                    "MCP_UNKNOWN_OUTCOME" if execution.status == "unknown_outcome" else exc.code
                )
                execution.error_message = (
                    "External operation may have completed; manual reconciliation is required."
                    if execution.status == "unknown_outcome"
                    else exc.message
                )
                attempt_record.status = execution.status
                attempt_record.error_code = execution.error_code
                attempt_record.error_message = execution.error_message
                attempt_record.completed_at = _now()
                execution.duration_ms = round((time.perf_counter() - started) * 1000)
                execution.completed_at = _now()
                execution.updated_at = _now()
                self._event(
                    db,
                    execution_id=execution.id,
                    server_id=server.id,
                    tool_id=tool.id,
                    event_type=(
                        "mcp.tool.unknown_outcome"
                        if execution.status == "unknown_outcome"
                        else "mcp.tool.failed"
                    ),
                    data={"error_code": execution.error_code},
                )
                db.commit()
                raise MCPExecutionError(execution.error_code, execution.error_message) from exc
            except asyncio.CancelledError:
                attempt_record.status = "cancelled"
                attempt_record.error_code = "MCP_CANCELLED"
                attempt_record.error_message = (
                    "Cancellation requested; remote side effect was not reverted."
                    if request_sent and not binding.idempotent
                    else "MCP cancellation requested."
                )
                attempt_record.completed_at = _now()
                execution.status = "cancelled"
                execution.cancel_requested = True
                execution.error_code = "MCP_CANCELLED"
                execution.error_message = attempt_record.error_message
                execution.completed_at = _now()
                execution.updated_at = _now()
                self._event(
                    db,
                    execution_id=execution.id,
                    server_id=server.id,
                    tool_id=tool.id,
                    event_type="mcp.tool.cancelled",
                    data={"error_code": execution.error_code},
                )
                db.commit()
                raise
