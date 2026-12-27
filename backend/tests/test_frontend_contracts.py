import pytest
from pydantic import ValidationError

from app.data_query.schemas import DataSourceCreate, DataSourceUpdate
from app.schemas.models import (
    DataAssetCreate,
    DataAssetUpdate,
    ProjectCreate,
    ProjectUpdate,
    RoleCreate,
    UserCreate,
)


def test_project_create_contract_rejects_invalid_color_and_unknown_fields():
    assert ProjectCreate(name="项目 A").color == "#2f80ed"
    with pytest.raises(ValidationError):
        ProjectCreate(name="项目 A", color="blue")
    with pytest.raises(ValidationError):
        ProjectCreate(name="项目 A", owner_password="secret")


def test_project_and_asset_updates_are_partial_contracts():
    assert ProjectUpdate(description="更新说明").model_dump(exclude_unset=True) == {
        "description": "更新说明"
    }
    assert DataAssetUpdate(tags=["矿种", "异常"]).tags == ["矿种", "异常"]
    assert DataAssetCreate(
        name="化探异常",
        type="矢量图层",
        source="PostGIS-地质库",
        project_id="project_001",
    ).project_id == "project_001"


def test_data_source_contract_never_accepts_raw_password_fields():
    source = DataSourceCreate(
        name="PostGIS",
        type="PostGIS",
        connection_ref="secret://data-source/postgis",
    )
    assert source.read_only is True
    with pytest.raises(ValidationError):
        DataSourceCreate(
            name="PostGIS",
            type="PostGIS",
            connection_ref="secret://data-source/postgis",
            password="plain-text",
        )
    assert DataSourceUpdate(status="disabled").status == "disabled"


def test_user_role_contracts_are_explicit_and_bounded():
    assert UserCreate(name="admin", email="admin@example.com", role="admin").status == "enabled"
    assert RoleCreate(name="分析员", permissions=["project.read", "data.query"]).permissions == [
        "project.read",
        "data.query",
    ]
