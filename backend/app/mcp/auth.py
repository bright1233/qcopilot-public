from __future__ import annotations

from app.core.exceptions import PermissionDeniedError
from app.db.models import MCPServer
from app.mcp.connection import MCPConnectionContext, MCPConnectionError
from app.mcp.credential_metadata import CredentialMetadataService
from app.mcp.credentials import CredentialNotFound, EnvironmentCredentialStore


class MCPAuthManager:
    """Resolve scoped MCP auth without passing QCopilot login tokens through."""

    def __init__(
        self,
        *,
        secret_store: EnvironmentCredentialStore | None = None,
        metadata_service: CredentialMetadataService | None = None,
    ) -> None:
        self.secret_store = secret_store or EnvironmentCredentialStore()
        self.metadata_service = metadata_service or CredentialMetadataService()

    def headers(self, server: MCPServer, context: MCPConnectionContext) -> dict[str, str]:
        if server.auth_type == "none":
            return {}
        if not server.credential_ref:
            raise MCPConnectionError("MCP_AUTH_REQUIRED", "MCP credential reference is missing")
        if server.auth_type == "oauth2":
            raise MCPConnectionError("MCP_AUTH_REQUIRED", "OAuth2 authorization is not configured")
        try:
            self.metadata_service.resolve(
                server.credential_ref,
                server_id=server.id,
                user_id=context.user_id,
                organization_id=context.organization_id,
                project_id=context.project_id,
            )
            secret = self.secret_store.get(server.credential_ref)
        except (CredentialNotFound, PermissionDeniedError) as exc:
            raise MCPConnectionError("MCP_AUTH_REQUIRED", "MCP credential is unavailable") from exc
        if server.auth_type == "bearer":
            return {"Authorization": f"Bearer {secret}"}
        if server.auth_type == "api_key_header":
            return {"X-API-Key": secret}
        raise MCPConnectionError("MCP_AUTH_FAILED", "Unsupported MCP authentication type")
