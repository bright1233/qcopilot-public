from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.db.models import MCPServer, MCPStdioProfile
from app.mcp.credential_metadata import CredentialMetadataService
from app.mcp.credentials import EnvironmentCredentialStore
from app.mcp.registry import _session_factory
from app.mcp.security import EgressPolicy, MCPSSRFBlocked


class MCPConnectionError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _http_status_code(exc: BaseException) -> int | None:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code
    children = getattr(exc, "exceptions", None)
    if children:
        for child in children:
            status = _http_status_code(child)
            if status is not None:
                return status
    return None


@dataclass(frozen=True)
class MCPConnectionContext:
    user_id: str = "user_admin"
    organization_id: str | None = None
    project_id: str | None = None
    direct_stdio_worker: bool = False


class MCPConnectionManager:
    """Open a policy-checked MCP protocol session.

    The manager never accepts a URL or remote tool name from a chat request;
    callers must pass the persisted Server Registry record.
    """

    def __init__(
        self,
        *,
        credential_store: EnvironmentCredentialStore | None = None,
        egress_policy: EgressPolicy | None = None,
        database_url: str | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.credential_store = credential_store or EnvironmentCredentialStore()
        from app.mcp.auth import MCPAuthManager

        self.auth_manager = MCPAuthManager(
            secret_store=self.credential_store,
            metadata_service=CredentialMetadataService(database_url, settings=self.settings),
        )
        self.egress_policy = egress_policy or EgressPolicy(
            allowed_hosts=frozenset(
                item.strip().lower()
                for item in self.settings.mcp_egress_allowed_hosts.split(",")
                if item.strip()
            ),
            allowed_networks=tuple(
                item.strip()
                for item in self.settings.mcp_egress_allowed_networks.split(",")
                if item.strip()
            ),
                allow_private=bool(self.settings.mcp_egress_allowed_networks.strip()),
            )
        self.session_factory = _session_factory(database_url, settings=self.settings)

    def _headers(
        self, server: MCPServer, context: MCPConnectionContext
    ) -> dict[str, str]:
        return self.auth_manager.headers(server, context)

    def connection_key(
        self, server: MCPServer, context: MCPConnectionContext | None = None
    ) -> tuple[str, str, str]:
        """Return the isolation key for a future/reused MCP session.

        A session may only be reused when all three dimensions match.  The
        credential value itself is never part of the key; the persisted
        credential identity is sufficient and keeps secrets out of logs.
        """
        context = context or MCPConnectionContext()
        scope = ":".join(
            (
                context.user_id,
                context.organization_id or "-",
                context.project_id or "-",
            )
        )
        return (server.id, server.credential_ref or "anonymous", scope)

    def _stdio_parameters(self, server: MCPServer) -> StdioServerParameters:
        if not server.stdio_profile_id:
            raise MCPConnectionError("MCP_STDIO_BLOCKED", "stdio profile is missing")
        with self.session_factory() as db:
            profile = db.scalar(
                select(MCPStdioProfile).where(MCPStdioProfile.id == server.stdio_profile_id)
            )
            if profile is None or not profile.enabled:
                raise MCPConnectionError("MCP_STDIO_BLOCKED", "stdio profile is disabled")
            executable = Path(profile.executable_ref)
            if not executable.is_absolute() or not executable.is_file():
                raise MCPConnectionError("MCP_STDIO_BLOCKED", "stdio executable is not approved")
            args = [str(value) for value in (profile.args_template_json or [])]
            if any("\x00" in value for value in args):
                raise MCPConnectionError("MCP_STDIO_BLOCKED", "stdio arguments contain NUL")
            environment = {
                name: os.environ[name]
                for name in (profile.environment_allowlist_json or [])
                if name in os.environ and not name.upper().endswith(("API_KEY", "TOKEN", "SECRET"))
            }
            cwd = profile.working_directory_ref
            if cwd and not Path(cwd).is_dir():
                raise MCPConnectionError("MCP_STDIO_BLOCKED", "stdio working directory is invalid")
            return StdioServerParameters(
                command=str(executable),
                args=args,
                env=environment,
                cwd=cwd,
            )

    @asynccontextmanager
    async def open(
        self,
        server: MCPServer,
        *,
        context: MCPConnectionContext | None = None,
    ) -> AsyncIterator[tuple[ClientSession, dict[str, Any]]]:
        context = context or MCPConnectionContext()
        if not server.enabled and server.status not in {"draft", "unknown"}:
            raise MCPConnectionError("MCP_TOOL_DISABLED", "MCP server is disabled")
        if server.transport == "streamable_http":
            if not self.settings.mcp_http_enabled:
                raise MCPConnectionError("MCP_SERVER_UNREACHABLE", "MCP HTTP transport is disabled")
            if not server.endpoint:
                raise MCPConnectionError("MCP_SERVER_UNREACHABLE", "MCP endpoint is missing")
            try:
                await self.egress_policy.resolve_and_validate(server.endpoint)
            except MCPSSRFBlocked as exc:
                raise MCPConnectionError("MCP_SSRF_BLOCKED", str(exc)) from exc
            headers = self._headers(server, context)
            timeout = httpx.Timeout(
                connect=server.connect_timeout_ms / 1000,
                read=server.request_timeout_ms / 1000,
                write=server.request_timeout_ms / 1000,
                pool=server.connect_timeout_ms / 1000,
            )
            async with httpx.AsyncClient(
                headers=headers,
                timeout=timeout,
                follow_redirects=False,
            ) as client:
                try:
                    async with streamable_http_client(
                        server.endpoint, http_client=client
                    ) as (read_stream, write_stream, _get_session_id):
                        async with ClientSession(
                            read_stream,
                            write_stream,
                            read_timeout_seconds=timedelta(
                                seconds=server.request_timeout_ms / 1000
                            ),
                        ) as session:
                            initialize = await session.initialize()
                            yield session, initialize.model_dump(mode="json")
                except MCPConnectionError:
                    raise
                except Exception as exc:
                    status_code = _http_status_code(exc)
                    if status_code in {401, 403}:
                        raise MCPConnectionError(
                            "MCP_AUTH_FAILED", "MCP server rejected the configured credential"
                        ) from exc
                    if status_code == 429:
                        raise MCPConnectionError(
                            "MCP_RATE_LIMITED", "MCP server rate limited the request"
                        ) from exc
                    if status_code and 500 <= status_code <= 599:
                        raise MCPConnectionError(
                            "MCP_HTTP_5XX", "MCP server returned a temporary HTTP error"
                        ) from exc
                    raise MCPConnectionError(
                        "MCP_SERVER_UNREACHABLE", "MCP Streamable HTTP connection failed"
                    ) from exc
            return
        if server.transport == "stdio":
            if not self.settings.mcp_stdio_enabled:
                raise MCPConnectionError("MCP_STDIO_BLOCKED", "MCP stdio transport is disabled")
            if not context.direct_stdio_worker:
                raise MCPConnectionError(
                    "MCP_STDIO_BLOCKED", "stdio MCP connections must run in mcp.local worker"
                )
            parameters = self._stdio_parameters(server)
            try:
                async with stdio_client(parameters) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as session:
                        initialize = await session.initialize()
                        yield session, initialize.model_dump(mode="json")
            except MCPConnectionError:
                raise
            except Exception as exc:
                raise MCPConnectionError(
                    "MCP_SERVER_UNREACHABLE", "MCP stdio connection failed"
                ) from exc
            return
        raise MCPConnectionError(
            "MCP_SERVER_UNREACHABLE", "SSE transport is compatibility-disabled"
        )
