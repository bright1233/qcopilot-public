from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.core.auth import hash_password, verify_password
from app.core.config import settings
from app.core.security import (
    _permissions_for_user,
    has_project_access,
    has_project_read_access,
)
from app.main import app
from app.repositories.factory import governance_repository

client = TestClient(app)


def test_password_hash_is_salted_and_verifiable() -> None:
    encoded = hash_password("a-secure-test-password")
    assert encoded != hash_password("a-secure-test-password")
    from app.core.auth import verify_password

    assert verify_password("a-secure-test-password", encoded)
    assert not verify_password("wrong-password", encoded)


def test_password_minimum_length_is_eight_characters() -> None:
    with pytest.raises(ValueError, match="at least 8 characters"):
        hash_password("1234567")
    assert verify_password("12345678", hash_password("12345678"))


def test_protected_routes_return_401_when_auth_is_required(monkeypatch) -> None:
    monkeypatch.setattr(settings, "auth_required", True)
    response = client.get("/api/v1/projects")
    assert response.status_code == 401
    assert response.json()["code"] == 40100


def test_production_routes_fail_closed_when_auth_is_not_enabled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "runtime_profile", "production")
    monkeypatch.setattr(settings, "auth_required", False)
    response = client.get("/api/v1/projects")
    assert response.status_code == 401
    assert response.json()["code"] == 40100


def test_login_me_refresh_logout_and_project_access(monkeypatch) -> None:
    user = {
        "id": "user_auth_test",
        "name": "auth-test",
        "email": "auth-test@example.com",
        "role": "系统管理员",
        "status": "enabled",
        "password_hash": hash_password("a-secure-test-password"),
    }
    sessions: dict[str, dict] = {}
    monkeypatch.setattr(settings, "auth_required", True)
    monkeypatch.setattr(governance_repository, "get_user_auth", lambda _identifier: user.copy())
    monkeypatch.setattr(governance_repository, "touch_user_login", lambda _user_id: None)
    monkeypatch.setattr(governance_repository, "list_roles", lambda: [])
    monkeypatch.setattr(
        governance_repository,
        "create_auth_session",
        lambda user_id, session_id, refresh_token_hash, expires_at: sessions.update(
            {
                session_id: {
                    "id": session_id,
                    "user_id": user_id,
                    "refresh_token_hash": refresh_token_hash,
                    "expires_at": expires_at,
                    "revoked_at": None,
                }
            }
        ),
    )
    monkeypatch.setattr(
        governance_repository,
        "get_auth_session_by_hash",
        lambda token_hash: next(
            (item.copy() for item in sessions.values() if item["refresh_token_hash"] == token_hash),
            None,
        ),
    )
    monkeypatch.setattr(
        governance_repository,
        "get_auth_session",
        lambda session_id: sessions.get(session_id, {}).copy() or None,
    )
    monkeypatch.setattr(
        governance_repository,
        "touch_auth_session",
        lambda session_id, when=None: sessions[session_id].update(last_used_at=when),
    )
    monkeypatch.setattr(
        governance_repository,
        "revoke_auth_session",
        lambda session_id, when=None: sessions[session_id].update(
            revoked_at=when or datetime.now(UTC)
        ),
    )

    login = client.post(
        "/api/v1/auth/login",
        json={"identifier": "auth-test@example.com", "password": "a-secure-test-password"},
    )
    assert login.status_code == 200
    tokens = login.json()["data"]
    access = tokens["access_token"]
    refresh = tokens["refresh_token"]

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 200
    assert me.json()["data"]["id"] == "user_auth_test"

    renewed = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert renewed.status_code == 200
    assert renewed.json()["data"]["user"]["id"] == "user_auth_test"

    logged_out = client.post("/api/v1/auth/logout", json={"refresh_token": refresh})
    assert logged_out.status_code == 200
    assert sessions[next(iter(sessions))]["revoked_at"] is not None

    revoked_me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert revoked_me.status_code == 401


def test_project_access_is_not_granted_by_client_user_id(monkeypatch) -> None:
    user = {"id": "user_a", "permissions": []}
    monkeypatch.setattr(
        governance_repository, "list_project_ids_for_user", lambda _user_id: ["project_a"]
    )
    monkeypatch.setattr(
        governance_repository,
        "get_project_member_role",
        lambda *, user_id, project_id: (
            "editor" if user_id == "user_a" and project_id == "project_a" else None
        ),
    )
    assert has_project_access(user, "project_a")
    assert not has_project_access(user, "project_b")
    assert has_project_access({"id": "user_a", "permissions": ["*"]}, "project_b")


def test_missing_project_role_fails_closed_for_writes(monkeypatch) -> None:
    user = {"id": "user_a", "permissions": []}
    monkeypatch.setattr(
        governance_repository, "list_project_ids_for_user", lambda _user_id: ["project_a"]
    )
    monkeypatch.setattr(governance_repository, "get_project_member_role", lambda **_kwargs: None)
    assert not has_project_access(user, "project_a")


def test_unknown_project_role_fails_closed_for_writes(monkeypatch) -> None:
    user = {"id": "user_a", "permissions": []}
    monkeypatch.setattr(
        governance_repository,
        "get_project_member_role",
        lambda **_kwargs: "custom_unreviewed_role",
    )
    assert not has_project_access(user, "project_a")


def test_ordinary_users_can_read_public_projects_but_not_write(monkeypatch) -> None:
    monkeypatch.setattr(governance_repository, "list_roles", lambda: [])
    monkeypatch.setattr(
        governance_repository,
        "get_project_member_role",
        lambda **_kwargs: "viewer",
    )
    user = {"id": "user_viewer", "role": "普通用户"}

    permissions = _permissions_for_user(user)
    user["permissions"] = permissions

    assert "projects.read.all" in permissions
    assert has_project_read_access(user, "project_public")
    assert not has_project_access(user, "project_public")


def test_user_admin_create_hashes_initial_password(monkeypatch) -> None:
    captured: dict = {}

    def create_user(payload: dict) -> dict:
        captured.update(payload)
        return {
            "id": "user_created",
            "name": payload["name"],
            "email": payload["email"],
            "role": payload["role"],
            "status": "enabled",
            "last_login": "—",
        }

    monkeypatch.setattr(governance_repository, "create_user", create_user)
    response = client.post(
        "/api/v1/users",
        json={
            "name": "created-user",
            "email": "created@example.com",
            "role": "普通用户",
            "status": "enabled",
            "initial_password": "a-valid-test-password",
        },
    )
    assert response.status_code == 200
    assert verify_password("a-valid-test-password", captured["password_hash"])
    assert "initial_password" not in captured


def test_user_admin_list_includes_current_administrator(monkeypatch) -> None:
    monkeypatch.setattr(governance_repository, "list_users", lambda: [])
    response = client.get("/api/v1/users")
    assert response.status_code == 200
    assert response.json()["data"]["items"] == [
        {
            "id": "user_admin",
            "name": "admin",
            "email": "admin@localhost",
            "role": "系统管理员",
            "status": "enabled",
            "last_login": "—",
        }
    ]
