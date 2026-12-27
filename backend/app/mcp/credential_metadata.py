from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from uuid import uuid4

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.exceptions import PermissionDeniedError
from app.db.models import MCPCredentialMetadata
from app.mcp.authorization import has_mcp_management_permission
from app.mcp.registry import mcp_database_url


def _now() -> datetime:
    return datetime.now(UTC)


@lru_cache(maxsize=16)
def _metadata_engine(url: str, connect_timeout: int = 5) -> Engine:
    kwargs = {"pool_pre_ping": True}
    if url.startswith("postgresql"):
        kwargs.update({"pool_size": 50, "max_overflow": 50, "pool_timeout": 30})
        kwargs["connect_args"] = {"connect_timeout": connect_timeout}
    return create_engine(url, **kwargs)


class CredentialMetadataService:
    """Persist non-secret credential metadata and enforce ownership scope."""

    def __init__(
        self,
        database_url: str | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.database_url = database_url
        url = database_url or mcp_database_url(self.settings)
        self.session_factory = sessionmaker(
            bind=_metadata_engine(url, self.settings.database_connect_timeout),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def bind(
        self,
        *,
        server_id: str,
        credential_ref: str,
        credential_owner: str,
        credential_type: str,
        organization_id: str | None = None,
        project_id: str | None = None,
        user_id: str | None = None,
        expires_at: datetime | None = None,
        metadata: dict | None = None,
    ) -> MCPCredentialMetadata:
        now = _now()
        item = MCPCredentialMetadata(
            id=f"mcp_credential_{uuid4().hex[:24]}",
            credential_ref=credential_ref,
            server_id=server_id,
            credential_owner=credential_owner,
            credential_type=credential_type,
            organization_id=organization_id,
            project_id=project_id,
            user_id=user_id,
            expires_at=expires_at,
            metadata_json=metadata or {},
            revoked=False,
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
            server_id=result.server_id,
            event_type="mcp.credential.bound",
            actor_id=credential_owner,
            data={"credential_ref": credential_ref, "credential_type": credential_type},
            database_url=self.database_url,
            session_factory=self.session_factory,
        )
        return result

    def resolve(
        self,
        credential_ref: str,
        *,
        server_id: str,
        user_id: str,
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> MCPCredentialMetadata:
        with self.session_factory() as session:
            item = session.scalar(
                select(MCPCredentialMetadata).where(
                    MCPCredentialMetadata.credential_ref == credential_ref,
                    MCPCredentialMetadata.server_id == server_id,
                )
            )
            if item is None or item.revoked:
                raise PermissionDeniedError("MCP credential is unavailable")
            if item.expires_at and item.expires_at <= _now():
                raise PermissionDeniedError("MCP credential has expired")
            if item.user_id and item.user_id != user_id:
                raise PermissionDeniedError("MCP credential user scope denied")
            if item.organization_id and item.organization_id != organization_id:
                raise PermissionDeniedError("MCP credential organization scope denied")
            if item.project_id and item.project_id != project_id:
                raise PermissionDeniedError("MCP credential project scope denied")
            session.expunge(item)
            return item

    def revoke(
        self,
        credential_ref: str,
        *,
        user_id: str,
        permissions=(),
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> None:
        with self.session_factory() as session:
            item = session.scalar(
                select(MCPCredentialMetadata).where(
                    MCPCredentialMetadata.credential_ref == credential_ref
                )
            )
            if item is None:
                return
            if item.credential_owner != user_id and not has_mcp_management_permission(permissions):
                raise PermissionDeniedError("MCP credential revoke denied")
            if item.organization_id and item.organization_id != organization_id:
                raise PermissionDeniedError("MCP credential organization scope denied")
            if item.project_id and item.project_id != project_id:
                raise PermissionDeniedError("MCP credential project scope denied")
            item.revoked = True
            item.updated_at = _now()
            session.commit()
            server_id = item.server_id
        from app.mcp.audit import record_audit

        record_audit(
            server_id=server_id,
            event_type="mcp.credential.revoked",
            actor_id=user_id,
            data={"credential_ref": credential_ref},
            database_url=self.database_url,
            session_factory=self.session_factory,
        )
