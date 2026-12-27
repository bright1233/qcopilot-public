from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any
from uuid import uuid4

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.db.models import MCPServer
from app.mcp.authorization import has_mcp_permission, require_mcp_management_permission
from app.mcp.schemas import MCPServerCreate, MCPServerPatch
from app.mcp.security import validate_http_endpoint_shape


def _now() -> datetime:
    return datetime.now(UTC)


def mcp_database_url(config: Settings | None = None) -> str:
    runtime_settings = config or get_settings()
    return (
        runtime_settings.report_database_url
        or runtime_settings.stage4_database_url
        or runtime_settings.database_url
    )


@lru_cache(maxsize=16)
def _mcp_engine(url: str, connect_timeout: int = 5) -> Engine:
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if url.startswith("postgresql"):
        kwargs.update({"pool_size": 50, "max_overflow": 50, "pool_timeout": 30})
        kwargs["connect_args"] = {"connect_timeout": connect_timeout}
    return create_engine(url, **kwargs)


def _session_factory(
    database_url: str | None = None,
    *,
    settings: Settings | None = None,
) -> sessionmaker[Session]:
    config = settings or get_settings()
    url = database_url or mcp_database_url(config)
    return sessionmaker(
        bind=_mcp_engine(url, config.database_connect_timeout),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def _scope_visible(
    server: MCPServer,
    *,
    user_id: str,
    permissions: Iterable[str] = (),
    organization_id: str | None,
    project_id: str | None,
) -> bool:
    if has_mcp_permission(permissions, "*"):
        return True
    if server.scope_type == "system":
        return True
    if server.scope_type == "organization":
        return bool(server.organization_id and server.organization_id == organization_id)
    if server.scope_type == "project":
        return bool(server.project_id and server.project_id == project_id)
    return bool(server.owner_user_id and server.owner_user_id == user_id)


class MCPServerRegistry:
    def __init__(
        self,
        database_url: str | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.database_url = database_url
        self.session_factory = _session_factory(database_url, settings=self.settings)

    def create(
        self,
        payload: MCPServerCreate,
        *,
        created_by: str,
        permissions: Iterable[str] = (),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> MCPServer:
        if payload.scope_type in {"system", "organization"}:
            require_mcp_management_permission(permissions)
        elif payload.scope_type == "project" and not has_mcp_permission(permissions, "*"):
            if payload.project_id != project_id:
                raise PermissionDeniedError("MCP server project scope denied")
        elif payload.scope_type == "personal" and not has_mcp_permission(permissions, "*"):
            if payload.owner_user_id != created_by:
                raise PermissionDeniedError("MCP server owner scope denied")
        if (
            payload.organization_id
            and not has_mcp_permission(permissions, "*")
            and payload.organization_id != organization_id
        ):
            raise PermissionDeniedError("MCP server organization scope denied")
        if payload.transport == "streamable_http":
            validate_http_endpoint_shape(payload.endpoint or "")
        now = _now()
        item = MCPServer(
            id=f"mcp_server_{uuid4().hex[:24]}",
            server_key=payload.server_key,
            name=payload.name,
            description=payload.description,
            transport=payload.transport,
            endpoint=payload.endpoint,
            address=payload.endpoint,
            stdio_profile_id=payload.stdio_profile_id,
            scope_type=payload.scope_type,
            organization_id=payload.organization_id,
            project_id=payload.project_id,
            owner_user_id=payload.owner_user_id,
            auth_type=payload.auth_type,
            credential_ref=payload.credential_ref,
            status="draft",
            enabled=False,
            trust_level=payload.trust_level,
            risk_level=payload.risk_level,
            connect_timeout_ms=payload.connect_timeout_ms,
            request_timeout_ms=payload.request_timeout_ms,
            required_for_readiness=payload.required_for_readiness,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        with self.session_factory() as session:
            session.add(item)
            session.commit()
            session.refresh(item)
            result = item
        from app.mcp.audit import record_audit

        record_audit(
            server_id=result.id,
            event_type="mcp.server.created",
            actor_id=created_by,
            data={"server_key": result.server_key, "transport": result.transport},
            database_url=self.database_url,
            session_factory=self.session_factory,
        )
        return result

    def list(
        self,
        *,
        user_id: str,
        permissions: Iterable[str] = (),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> list[MCPServer]:
        with self.session_factory() as session:
            items = list(session.scalars(select(MCPServer).order_by(MCPServer.created_at.desc())))
            return [
                item
                for item in items
                if _scope_visible(
                    item,
                    user_id=user_id,
                    permissions=permissions,
                    organization_id=organization_id,
                    project_id=project_id,
                )
            ]

    def get(
        self,
        server_id: str,
        *,
        user_id: str,
        permissions: Iterable[str] = (),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> MCPServer:
        with self.session_factory() as session:
            item = session.get(MCPServer, server_id)
            if item is None:
                raise NotFoundError("MCP server not found", {"server_id": server_id})
            if not _scope_visible(
                item,
                user_id=user_id,
                permissions=permissions,
                organization_id=organization_id,
                project_id=project_id,
            ):
                raise PermissionDeniedError("MCP server scope denied", {"server_id": server_id})
            session.expunge(item)
            return item

    def patch(
        self,
        server_id: str,
        payload: MCPServerPatch,
        *,
        user_id: str,
        permissions: Iterable[str] = (),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> MCPServer:
        with self.session_factory() as session:
            item = session.get(MCPServer, server_id)
            if item is None:
                raise NotFoundError("MCP server not found", {"server_id": server_id})
            require_mcp_management_permission(permissions)
            if not _scope_visible(
                item,
                user_id=user_id,
                permissions=permissions,
                organization_id=organization_id,
                project_id=project_id,
            ):
                raise PermissionDeniedError("MCP server scope denied", {"server_id": server_id})
            changed_connection = False
            updates = payload.model_dump(exclude_unset=True)
            for key, value in updates.items():
                if key == "endpoint":
                    validate_http_endpoint_shape(value or "")
                    item.address = value
                    changed_connection = True
                elif key == "enabled":
                    item.enabled = bool(value)
                    item.status = "healthy" if value else "disabled"
                else:
                    setattr(item, key, value)
            if changed_connection:
                item.enabled = False
                item.status = "unknown"
            item.updated_at = _now()
            session.commit()
            session.refresh(item)
            result = item
        from app.mcp.audit import record_audit

        record_audit(
            server_id=result.id,
            event_type="mcp.server.updated",
            actor_id=user_id,
            data={"changed_connection": changed_connection},
            database_url=self.database_url,
            session_factory=self.session_factory,
        )
        return result

    def disable(
        self,
        server_id: str,
        *,
        user_id: str,
        permissions: Iterable[str] = (),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> MCPServer:
        return self.patch(
            server_id,
            MCPServerPatch(enabled=False),
            user_id=user_id,
            permissions=permissions,
            organization_id=organization_id,
            project_id=project_id,
        )


@lru_cache
def _default_mcp_registry() -> MCPServerRegistry:
    return MCPServerRegistry()


def get_mcp_registry(settings: Settings | None = None) -> MCPServerRegistry:
    return _default_mcp_registry() if settings is None else MCPServerRegistry(settings=settings)


get_mcp_registry.cache_clear = _default_mcp_registry.cache_clear
