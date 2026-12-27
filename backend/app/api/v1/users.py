from fastapi import APIRouter, Query, Request

from app.core.auth import hash_password
from app.core.exceptions import ConflictError, NotFoundError
from app.core.response import ApiEnvelope, success
from app.core.security import require_permission
from app.repositories.factory import governance_repository
from app.schemas.models import (
    RoleCreate,
    RoleRead,
    RolesData,
    RoleUpdate,
    UserCreate,
    UserRead,
    UsersData,
    UserUpdate,
)

router = APIRouter()


def _require_user_admin(request: Request) -> None:
    user = getattr(request.state, "current_user", None)
    if user:
        require_permission(user, "users.manage")


def _actor_id(request: Request) -> str:
    return str((getattr(request.state, "current_user", None) or {}).get("id", "system"))


@router.get("", response_model=ApiEnvelope[UsersData], summary="List users")
async def list_users(
    request: Request, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)
):
    _require_user_admin(request)
    raw_items = governance_repository.list_users()
    current_user = getattr(request.state, "current_user", None) or {
        "id": "user_admin",
        "name": "admin",
        "email": "admin@localhost",
        "role": "系统管理员",
        "status": "enabled",
    }
    if current_user and not any(item.get("id") == current_user.get("id") for item in raw_items):
        raw_items = [
            {
                "id": current_user.get("id", "user_admin"),
                "name": current_user.get("name", "admin"),
                "email": current_user.get("email", "admin@localhost"),
                "role": current_user.get("role", "系统管理员"),
                "status": current_user.get("status", "enabled"),
                "last_login": "—",
            },
            *raw_items,
        ]
    items = [UserRead.model_validate(item) for item in raw_items]
    return success(
        request,
        UsersData(
            items=items[(page - 1) * page_size : page * page_size],
            total=len(items),
            page=page,
            page_size=page_size,
        ),
    )


@router.get("/roles", response_model=ApiEnvelope[RolesData], summary="List roles")
async def list_roles(
    request: Request, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)
):
    _require_user_admin(request)
    items = [RoleRead.model_validate(item) for item in governance_repository.list_roles()]
    return success(
        request,
        RolesData(
            items=items[(page - 1) * page_size : page * page_size],
            total=len(items),
            page=page,
            page_size=page_size,
        ),
    )


@router.post("", response_model=ApiEnvelope[UserRead], summary="Create user")
async def create_user(payload: UserCreate, request: Request):
    _require_user_admin(request)
    values = payload.model_dump(exclude={"initial_password"})
    if payload.initial_password:
        values["password_hash"] = hash_password(payload.initial_password)
    user = governance_repository.create_user(values)
    return success(request, UserRead.model_validate(user), message="user created")


@router.patch("/{user_id}", response_model=ApiEnvelope[UserRead], summary="Update user")
async def update_user(user_id: str, payload: UserUpdate, request: Request):
    _require_user_admin(request)
    try:
        user = governance_repository.update_user_as(
            user_id,
            payload.model_dump(exclude_unset=True),
            actor_user_id=_actor_id(request),
        )
    except ValueError as exc:
        raise ConflictError(str(exc), {"user_id": user_id}) from exc
    if not user:
        raise NotFoundError("user not found", {"user_id": user_id})
    return success(request, UserRead.model_validate(user), message="user updated")


@router.post("/{user_id}/archive", response_model=ApiEnvelope[UserRead], summary="Disable user")
async def archive_user(user_id: str, request: Request):
    _require_user_admin(request)
    try:
        user = governance_repository.archive_user(user_id, actor_user_id=_actor_id(request))
    except ValueError as exc:
        raise ConflictError(str(exc), {"user_id": user_id}) from exc
    if not user:
        raise NotFoundError("user not found", {"user_id": user_id})
    governance_repository.record_governance_audit(
        actor_user_id=_actor_id(request),
        action="user.archive",
        entity_type="user",
        entity_id=user_id,
        fields=["status"],
    )
    return success(request, UserRead.model_validate(user), message="user disabled")


@router.post("/roles", response_model=ApiEnvelope[RoleRead], summary="Create role")
async def create_role(payload: RoleCreate, request: Request):
    _require_user_admin(request)
    role = governance_repository.create_role(payload.model_dump())
    return success(request, RoleRead.model_validate(role), message="role created")


@router.patch("/roles/{role_id}", response_model=ApiEnvelope[RoleRead], summary="Update role")
async def update_role(role_id: str, payload: RoleUpdate, request: Request):
    _require_user_admin(request)
    try:
        role = governance_repository.update_role_as(
            role_id,
            payload.model_dump(exclude_unset=True),
            actor_user_id=_actor_id(request),
        )
    except ValueError as exc:
        raise ConflictError(str(exc), {"role_id": role_id}) from exc
    if not role:
        raise NotFoundError("role not found", {"role_id": role_id})
    return success(request, RoleRead.model_validate(role), message="role updated")


@router.delete("/roles/{role_id}", summary="Delete role")
async def delete_role(role_id: str, request: Request):
    _require_user_admin(request)
    try:
        deleted = governance_repository.delete_role(role_id)
    except ValueError as exc:
        raise ConflictError(str(exc), {"role_id": role_id}) from exc
    if deleted is None:
        raise NotFoundError("role not found", {"role_id": role_id})
    governance_repository.record_governance_audit(
        actor_user_id=_actor_id(request),
        action="role.delete",
        entity_type="role",
        entity_id=role_id,
        fields=["*"],
    )
    return success(request, {"id": role_id, "deleted": True}, message="role deleted")
