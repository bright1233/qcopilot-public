from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.core.auth import (
    hash_password,
    hash_refresh_token,
    issue_access_token,
    issue_refresh_token,
    new_session_id,
    public_user,
    refresh_expiry,
    verify_password,
)
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError
from app.core.response import ApiEnvelope, success
from app.core.security import _permissions_for_user, get_current_user, require_permission
from app.repositories.factory import governance_repository
from app.schemas.models import (
    AuthUserRead,
    LoginRequest,
    LogoutRequest,
    PasswordChangeRequest,
    PasswordResetRequest,
    RefreshTokenRequest,
    TokenResponse,
)

router = APIRouter()


def _authenticate(identifier: str, password: str) -> dict[str, Any]:
    user = governance_repository.get_user_auth(identifier)
    if not user or user.get("status") not in {"enabled", "启用"}:
        raise AuthenticationError("invalid credentials")
    if not verify_password(password, user.get("password_hash")):
        raise AuthenticationError("invalid credentials")
    governance_repository.touch_user_login(user["id"])
    return user


def _issue_tokens(user: dict[str, Any]) -> TokenResponse:
    settings = get_settings()
    session_id = new_session_id()
    refresh_token = issue_refresh_token()
    governance_repository.create_auth_session(
        user_id=user["id"],
        session_id=session_id,
        refresh_token_hash=hash_refresh_token(refresh_token),
        expires_at=refresh_expiry(),
    )
    permissions = _permissions_for_user(user)
    return TokenResponse(
        access_token=issue_access_token(user["id"], session_id),
        refresh_token=refresh_token,
        expires_in=settings.auth_access_ttl_seconds,
        user=AuthUserRead.model_validate(public_user(user, permissions)),
    )


@router.post("/login", response_model=ApiEnvelope[TokenResponse], summary="Login")
async def login(payload: LoginRequest, request: Request):
    return success(request, _issue_tokens(_authenticate(payload.identifier, payload.password)))


@router.post("/refresh", response_model=ApiEnvelope[TokenResponse], summary="Refresh access token")
async def refresh(payload: RefreshTokenRequest, request: Request):
    settings = get_settings()
    session = governance_repository.get_auth_session_by_hash(
        hash_refresh_token(payload.refresh_token)
    )
    now = datetime.now(UTC)
    if (
        not session
        or session.get("revoked_at") is not None
        or session.get("expires_at") is None
        or session["expires_at"] <= now
    ):
        raise AuthenticationError("invalid or expired refresh token")
    user = governance_repository.get_user_auth(session["user_id"])
    if not user or user.get("status") not in {"enabled", "启用"}:
        raise AuthenticationError("user is disabled or does not exist")
    governance_repository.touch_auth_session(session["id"], now)
    permissions = _permissions_for_user(user)
    return success(
        request,
        TokenResponse(
            access_token=issue_access_token(user["id"], session["id"]),
            refresh_token=payload.refresh_token,
            expires_in=settings.auth_access_ttl_seconds,
            user=AuthUserRead.model_validate(public_user(user, permissions)),
        ),
    )


@router.post("/logout", response_model=ApiEnvelope[dict[str, bool]], summary="Logout")
async def logout(payload: LogoutRequest, request: Request):
    if payload.refresh_token:
        session = governance_repository.get_auth_session_by_hash(
            hash_refresh_token(payload.refresh_token)
        )
        if session:
            governance_repository.revoke_auth_session(session["id"])
    return success(request, {"logged_out": True})


@router.get("/me", response_model=ApiEnvelope[AuthUserRead], summary="Get current user")
async def current_user(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    return success(request, AuthUserRead.model_validate(user))


@router.post(
    "/password/change",
    response_model=ApiEnvelope[dict[str, bool]],
    summary="Change current user password",
)
async def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    stored = governance_repository.get_user_auth(user["id"])
    if not stored or not verify_password(payload.current_password, stored.get("password_hash")):
        raise AuthenticationError("current password is invalid")
    if not governance_repository.update_user_password(
        user["id"], hash_password(payload.new_password)
    ):
        raise AuthenticationError("user does not exist")
    return success(request, {"changed": True})


@router.post(
    "/password/reset",
    response_model=ApiEnvelope[dict[str, bool]],
    summary="Reset another user's password",
)
async def reset_password(
    payload: PasswordResetRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),  # noqa: B008
):
    require_permission(user, "users.manage")
    if not governance_repository.update_user_password(
        payload.user_id, hash_password(payload.new_password)
    ):
        raise AuthenticationError("user does not exist")
    return success(request, {"reset": True})
