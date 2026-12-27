from fastapi.testclient import TestClient

from app.algorithm.catalog import AlgorithmCatalog, AlgorithmValidationError
from app.core.security import get_current_user
from app.main import app
from app.workflow.registry import build_gis_tool_registry

client = TestClient(app)


def test_builtin_algorithm_catalog_is_versioned_and_filterable() -> None:
    catalog = AlgorithmCatalog()
    items = catalog.list(category="vector", status="published")
    assert items
    assert all(item["version"].startswith("v") for item in items)
    assert all(item["published"] for item in items)
    assert catalog.get("vector.buffer", "v1")["handler"] == "vector_tools.buffer"


def test_new_raster_algorithms_are_cataloged_with_scenario_tags() -> None:
    catalog = AlgorithmCatalog()
    names = {item["id"] for item in catalog.list(status="published")}
    assert {
        "raster.hillshade",
        "raster.zonal_statistics",
        "raster.weighted_overlay",
    }.issubset(names)
    registry = build_gis_tool_registry()
    catalog.sync_registry(registry)
    assert "地形分析" in registry.get("raster.hillshade").scenario_tags
    assert "预测区类别划分" in registry.get("raster.weighted_overlay").scenario_tags
    overlay = catalog.get("raster.weighted_overlay", "v1")
    assert overlay["definition"]["catalog_domain"] == "预测区类别划分"
    assert overlay["definition"]["catalog_subcategory"] == "综合评价"


def test_algorithm_registration_rejects_untrusted_handler() -> None:
    catalog = AlgorithmCatalog()
    try:
        catalog.register(
            {
                "name": "vector.untrusted_test",
                "label": "不受信任算法",
                "description": "拒绝执行任意脚本",
                "category": "vector",
                "version": "v1",
                "handler": "__main__.arbitrary_code",
            },
            actor_id="user_admin",
        )
    except AlgorithmValidationError as exc:
        assert "受信任处理器" in str(exc.result)
    else:
        raise AssertionError("untrusted handler should not be registered")


def test_algorithm_management_routes_publish_and_disable_a_draft() -> None:
    name = "vector.catalog_api_test"
    payload = {
        "name": name,
        "label": "目录接口测试算法",
        "description": "用于算法目录生命周期契约测试",
        "category": "vector",
        "version": "v1",
        "handler": "vector_tools.buffer",
        "execution_backend": "geopandas",
        "resource_class": "cpu_light",
        "input_ports": [{"name": "input", "data_type": "AnyVector"}],
        "output_ports": [{"name": "output", "data_type": "AnyVector"}],
        "parameter_schema": {"type": "object"},
    }
    registered = client.post("/api/v1/algorithms", json=payload)
    assert registered.status_code == 200
    assert registered.json()["data"]["status"] == "draft"

    published = client.post(f"/api/v1/algorithms/{name}/versions/v1/publish", json={})
    assert published.status_code == 200
    assert published.json()["data"]["enabled"] is True

    disabled = client.post(f"/api/v1/algorithms/{name}/versions/v1/disable", json={})
    assert disabled.status_code == 200
    assert disabled.json()["data"]["status"] == "disabled"

    gis_tools = client.get("/api/v1/gis-tools", params={"query": name})
    assert gis_tools.status_code == 200
    assert gis_tools.json()["data"] == []


def test_published_algorithm_alias_is_loaded_by_a_fresh_workflow_registry() -> None:
    catalog = AlgorithmCatalog()
    name = "vector.fresh_registry_test"
    catalog.register(
        {
            "name": name,
            "label": "新注册矢量算法",
            "description": "复用已部署矢量适配器",
            "category": "vector",
            "version": "v1",
            "handler": "vector_tools.buffer",
            "input_ports": [{"name": "input", "data_type": "AnyVector"}],
        },
        actor_id="user_admin",
    )
    catalog.publish(name, "v1", actor_id="user_admin")
    registry = build_gis_tool_registry()
    catalog.sync_registry(registry)
    assert registry.get(name).enabled is True


def test_private_algorithm_is_visible_only_to_owner_and_never_to_gis_tools() -> None:
    catalog = AlgorithmCatalog()
    name = "vector.private_visibility_test"
    catalog.register(
        {
            "name": name,
            "label": "私有空间能力",
            "description": "只允许创建者在工作流草稿中使用",
            "category": "vector",
            "version": "v1",
            "handler": "vector_tools.buffer",
            "runtime_tool_name": "vector.buffer",
            "visibility": "private",
        },
        actor_id="alice",
    )
    assert any(
        item["id"] == name
        for item in catalog.list(actor_id="alice", permissions={"algorithm.read"})
    )
    assert not any(
        item["id"] == name
        for item in catalog.list(actor_id="bob", permissions={"algorithm.read"})
    )
    assert not any(
        item["id"] == name for item in catalog.list(status="published", public_only=True)
    )


def test_algorithm_management_api_requires_manage_permission() -> None:
    ordinary_user = {
        "id": "user_viewer",
        "name": "普通用户",
        "role": "普通用户",
        "permissions": ["algorithm.read"],
    }
    app.dependency_overrides[get_current_user] = lambda: ordinary_user
    try:
        readable = client.get("/api/v1/algorithms")
        assert readable.status_code == 200

        denied = client.post(
            "/api/v1/algorithms",
            json={
                "name": "vector.permission_matrix_test",
                "label": "权限矩阵测试",
                "category": "vector",
                "version": "v1",
                "handler": "vector_tools.buffer",
            },
        )
        assert denied.status_code == 403
        assert denied.json()["code"] == 40300
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_algorithm_manager_can_register_and_publish_a_version() -> None:
    manager = {
        "id": "algorithm_manager",
        "name": "算法管理员",
        "role": "算法管理员",
        "permissions": ["algorithm.read", "algorithm.manage"],
    }
    app.dependency_overrides[get_current_user] = lambda: manager
    name = "vector.permission_matrix_manager_test"
    payload = {
        "name": name,
        "label": "权限矩阵管理员测试",
        "description": "用于验证算法管理员生命周期权限",
        "category": "vector",
        "version": "v1",
        "handler": "vector_tools.buffer",
        "runtime_tool_name": "vector.buffer",
        "input_ports": [{"name": "input", "data_type": "AnyVector"}],
        "output_ports": [{"name": "output", "data_type": "AnyVector"}],
        "parameter_schema": {"type": "object"},
    }
    try:
        registered = client.post("/api/v1/algorithms", json=payload)
        assert registered.status_code == 200, registered.text
        published = client.post(f"/api/v1/algorithms/{name}/versions/v1/publish", json={})
        assert published.status_code == 200
        assert published.json()["data"]["published"] is True
    finally:
        app.dependency_overrides.pop(get_current_user, None)
