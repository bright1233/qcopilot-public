from __future__ import annotations

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.api.v1 import missions
from app.core.exceptions import PermissionDeniedError


def _request(permissions: list[str]) -> Request:
    request = Request(
        {"type": "http", "method": "GET", "path": "/missions", "headers": []}
    )
    request.state.current_user = {"id": "user-1", "permissions": permissions}
    return request


def test_mission_read_permission_is_required() -> None:
    missions._require_mission_permission(_request(["mission.read"]), "project-1", "mission.read")
    with pytest.raises(PermissionDeniedError):
        missions._require_mission_permission(
            _request(["projects.read.all"]), "project-1", "mission.read"
        )


def test_mission_manage_includes_execution_and_project_write(monkeypatch) -> None:
    monkeypatch.setattr(missions, "has_project_write_access", lambda _user, _project: True)
    missions._require_mission_permission(
        _request(["mission.manage"]),
        "project-1",
        "mission.execute",
        "mission.manage",
        project_write=True,
    )


def test_mission_execute_cannot_mutate_read_only_project(monkeypatch) -> None:
    monkeypatch.setattr(missions, "has_project_write_access", lambda _user, _project: False)
    with pytest.raises(HTTPException, match="project write permission"):
        missions._require_mission_permission(
            _request(["mission.execute"]),
            "project-1",
            "mission.execute",
            project_write=True,
        )


@pytest.mark.asyncio
async def test_mission_list_requires_project_read_scope(monkeypatch) -> None:
    class FakeRepository:
        def list_missions(self, _project_id):
            return [{"id": "mission-1"}]

    monkeypatch.setattr(missions, "_repository", lambda: FakeRepository())
    monkeypatch.setattr(missions, "has_project_read_access", lambda _user, _project: False)

    with pytest.raises(HTTPException, match="project permission"):
        await missions.list_missions(_request(["mission.read"]), "project-1")
