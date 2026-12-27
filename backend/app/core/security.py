from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import Header, Request

from app.core.auth import decode_access_token, public_user
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, PermissionDeniedError
from app.repositories.factory import governance_repository

DEFAULT_USER_READ_PERMISSIONS = [
    "projects.read.all",
    "mission.read",
    "data.read",
    "layers.read",
    "knowledge.read",
    "workflow.read",
    "algorithm.read",
    "report.read",
    "copilot.use",
    "memory.read",
    "mcp.resource.read",
]

_ADMIN_ROLES = {"admin", "administrator", "系统管理员", "role_admin"}
_PROJECT_WRITE_ROLES = {
    "owner",
    "editor",
    "member",
    "admin",
    "project_admin",
    "管理员",
    "项目管理员",
    "编辑",
    "编辑者",
}
_PERMISSION_ALIASES = {
    "项目查看": "projects.read.all",
    "项目只读": "projects.read.all",
    "项目读写": "projects.read.all",
    "数据查看": "data.read",
    "数据管理": "data.read",
    "图层查看": "layers.read",
    "空间分析": "layers.read",
    "知识库查看": "knowledge.read",
    "知识检索": "knowledge.read",
    "工作流查看": "workflow.read",
    "工作流生成": "workflow.write",
    "工作流执行": "workflow.execute",
    "工作流管理": "workflow.write",
    "算法查看": "algorithm.read",
    "算法管理": "algorithm.manage",
    "报告查看": "report.read",
    "报告生成": "report.generate",
    "报告管理": "report.write",
    "智能问答": "copilot.use",
    "MCP 资源查看": "mcp.resource.read",
    "MCP 工具执行": "mcp.tool.execute",
    "任务查看": "mission.read",
    "任务创建": "mission.write",
    "任务执行": "mission.execute",
    "任务管理": "mission.manage",
}


def _normalize_permissions(values: list[Any]) -> list[str]:
    normalized: list[str] = []
    for value in values:
        permission = _PERMISSION_ALIASES.get(str(value), str(value))
        if permission and permission not in normalized:
            normalized.append(permission)
    return normalized


def _permissions_for_user(user: dict[str, Any]) -> list[str]:
    role = str(user.get("role", ""))
    if role in _ADMIN_ROLES:
        return ["*"]
    for item in governance_repository.list_roles():
        if str(item.get("id")) == role or str(item.get("name")) == role:
            permissions = _normalize_permissions(list(item.get("permissions", [])))
            return list(dict.fromkeys([*DEFAULT_USER_READ_PERMISSIONS, *permissions]))
    return list(DEFAULT_USER_READ_PERMISSIONS)


def _development_user(user_id: str | None) -> dict[str, Any]:
    return {
        "id": user_id or "user_admin",
        "name": "admin",
        "email": "admin@localhost",
        "role": "系统管理员",
        "status": "enabled",
        "permissions": ["*"],
    }


async def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
) -> dict[str, Any]:
    settings = get_settings()
    if not settings.auth_required and settings.is_production_runtime:
        raise AuthenticationError("production authentication is required")
    if not settings.auth_required:
        user = _development_user(x_user_id)
        request.state.current_user = user
        return user
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AuthenticationError()
    payload = decode_access_token(authorization[7:].strip(), settings=settings)
    if not payload or not payload.get("sub") or not payload.get("sid"):
        raise AuthenticationError("invalid or expired access token")
    session = governance_repository.get_auth_session(str(payload["sid"]))
    now = datetime.now(UTC)
    if (
        not session
        or session.get("user_id") != str(payload["sub"])
        or session.get("revoked_at") is not None
        or session.get("expires_at") is None
        or session["expires_at"] <= now
    ):
        raise AuthenticationError("invalid or expired session")
    user = governance_repository.get_user_auth(str(payload["sub"]))
    if not user or user.get("status") != "enabled":
        raise AuthenticationError("user is disabled or does not exist")
    current_user = public_user(user, _permissions_for_user(user))
    request.state.current_user = current_user
    return current_user


def require_permission(user: dict[str, Any], permission: str) -> dict[str, Any]:
    permissions = set(user.get("permissions", []))
    if "*" not in permissions and permission not in permissions:
        raise PermissionDeniedError(detail={"permission": permission})
    return user


def has_global_project_read_access(user: dict[str, Any]) -> bool:
    permissions = set(user.get("permissions", []))
    return bool({"*", "projects.read.all"} & permissions)


def has_project_read_access(user: dict[str, Any], project_id: str) -> bool:
    if has_global_project_read_access(user):
        return True
    return project_id in set(governance_repository.list_project_ids_for_user(user["id"]))


def has_project_write_access(user: dict[str, Any], project_id: str) -> bool:
    if "*" in set(user.get("permissions", [])):
        return True
    if "projects.write.all" in set(user.get("permissions", [])):
        return True
    role = governance_repository.get_project_member_role(
        user_id=str(user["id"]), project_id=project_id
    )
    if role is None:
        # Membership without a readable role is not enough to authorize a
        # mutation.  Failing closed protects the project when the role lookup
        # is unavailable or the membership record is incomplete.
        return False
    normalized_role = str(role).strip().lower()
    return normalized_role in _PROJECT_WRITE_ROLES


def has_project_access(user: dict[str, Any], project_id: str) -> bool:
    """Backward-compatible write check for existing mutation call sites."""
    return has_project_write_access(user, project_id)
