from datetime import UTC, datetime

from app.db.base import Base
from app.db.models import DataAsset, DataSource, Project, ProjectMember, Role, User
from app.repositories.governance import GovernanceRepository


def _repository(tmp_path) -> GovernanceRepository:
    database_url = f"sqlite:///{tmp_path / 'governance.db'}"
    repository = GovernanceRepository(database_url)
    Base.metadata.create_all(
        repository.engine,
        tables=[
            Project.__table__,
            ProjectMember.__table__,
            DataAsset.__table__,
            DataSource.__table__,
            User.__table__,
            Role.__table__,
        ],
    )
    return repository


def test_governance_entities_survive_repository_reopen(tmp_path):
    repository = _repository(tmp_path)
    now = datetime.now(UTC)
    with repository.session_factory() as session:
        session.add(
            Project(
                id="project_real",
                name="脱敏示范项目",
                description="用于真实治理链路验收",
                status="active",
                updated_at=now,
                metadata_json={"type": "找矿预测", "color": "#123456"},
            )
        )
        session.add(
            DataAsset(
                id="asset_real",
                name="断裂线",
                asset_type="vector",
                source="workflow://run/faults",
                project_id="project_real",
                status="published",
                metadata_json={"crs": "EPSG:4490", "tags": ["断裂"]},
                updated_at=now,
            )
        )
        session.add(ProjectMember(project_id="project_real", user_id="user_real"))
        session.commit()

    reopened = GovernanceRepository(f"sqlite:///{tmp_path / 'governance.db'}")
    project = reopened.get_project("project_real")
    asset = reopened.get_data("asset_real")
    assert project is not None
    assert project["member_count"] == 1
    assert project["color"] == "#123456"
    assert asset is not None
    assert asset["project"] == "脱敏示范项目"
    assert asset["crs"] == "EPSG:4490"
    assert reopened.data_summary() == {
        "total": 1,
        "vector": 1,
        "raster": 0,
        "files": 0,
        "services": 0,
    }


def test_governance_crud_updates_only_persisted_fields(tmp_path):
    repository = _repository(tmp_path)
    project = repository.create_project(
        {"name": "新项目", "description": "描述", "type": "区域调查", "color": "#abcdef"}
    )
    updated = repository.update_project(project["id"], {"description": "已更新"})
    assert updated is not None
    assert updated["description"] == "已更新"
    assert repository.archive_project(project["id"])["status"] == "archived"

    asset = repository.create_data(
        {
            "name": "DEM",
            "type": "raster",
            "source": "workflow://run/dem",
            "project_id": project["id"],
            "crs": "EPSG:3857",
            "tags": ["地形"],
        }
    )
    assert repository.update_data(asset["id"], {"tags": ["地形", "DEM"]})["tags"] == [
        "地形",
        "DEM",
    ]
    assert repository.delete_data(asset["id"]) is True
    assert repository.get_data(asset["id"]) is None


def test_asset_type_contract_normalizes_legacy_display_values(tmp_path):
    repository = _repository(tmp_path)
    project = repository.create_project({"name": "类型兼容项目"})
    asset = repository.create_data(
        {
            "name": "历史栅格资产",
            "type": "栅格图层",
            "source": "真实数据源",
            "project_id": project["id"],
        }
    )

    assert asset["type"] == "raster"
    assert repository.data_summary([project["id"]]) == {
        "total": 1,
        "vector": 0,
        "raster": 1,
        "files": 0,
        "services": 0,
    }
    assert repository.update_data(asset["id"], {"type": "矢量图层"})["type"] == "vector"


def test_users_and_roles_are_durable_and_counts_are_derived(tmp_path):
    repository = _repository(tmp_path)
    role = repository.create_role(
        {"name": "分析员", "description": "查询与分析", "permissions": ["data.query"]}
    )
    user = repository.create_user(
        {"name": "analyst", "email": "analyst@example.com", "role": role["id"]}
    )
    assert user["last_login"] == "—"
    assert repository.list_roles()[0]["users"] == 1
    assert repository.update_user(user["id"], {"status": "disabled"})["status"] == "disabled"
    assert repository.update_role(role["id"], {"permissions": ["data.query", "rag.search"]})[
        "permissions"
    ] == ["data.query", "rag.search"]


def test_user_archive_and_role_delete_have_safety_guards(tmp_path):
    repository = _repository(tmp_path)
    role = repository.create_role({"name": "空角色", "description": "", "permissions": []})
    user = repository.create_user(
        {"name": "archive-user", "email": "archive@example.com", "role": "空角色"}
    )
    try:
        repository.archive_user(user["id"], actor_user_id=user["id"])
    except ValueError as exc:
        assert "自己" in str(exc)
    else:
        raise AssertionError("the current user must not be archived")

    assert repository.archive_user(user["id"], actor_user_id="another-user")["status"] == "disabled"
    try:
        repository.delete_role(role["id"])
    except ValueError as exc:
        assert "引用" in str(exc)
    else:
        raise AssertionError("a referenced role must not be deleted")

    repository.update_user(user["id"], {"role": "系统管理员"})
    assert repository.delete_role(role["id"]) is True
