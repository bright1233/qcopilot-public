from app.data_query.engine import DataQueryRequest
from app.data_query.strategy import AttrStrategy, FileStrategy, QueryStrategyResolver


def test_strategy_resolver_prefers_file_for_uploaded_file_request():
    result = QueryStrategyResolver.resolve("分析我上传的 CSV 文件")
    assert result.strategy == "file"
    assert "file_signal" in result.reason_codes


def test_strategy_resolver_uses_agent_for_spatial_request():
    result = QueryStrategyResolver.resolve("查询矿点附近的道路图层")
    assert result.strategy == "agent"


def test_strategy_resolver_defaults_to_attr():
    result = QueryStrategyResolver.resolve("统计铜矿点数量")
    assert result.strategy == "attr"


def test_explicit_query_strategy_is_preserved_and_alias_is_supported():
    result = QueryStrategyResolver.resolve("查询", "agent")
    assert result.strategy == "agent"
    request = DataQueryRequest(
        message="查询",
        project_id="p1",
        task_id="t1",
        query_strategy="attr",
    )
    assert request.strategy == "attr"


def test_file_strategy_returns_project_scoped_metadata(monkeypatch):
    class FakeGovernance:
        def list_data(self, **kwargs):
            assert kwargs["project_id"] == "p1"
            assert kwargs["asset_type"] == "file"
            return [{
                "id": "asset-1", "name": "地质报告", "filename": "report.pdf",
                "content_type": "application/pdf", "size_bytes": 12,
                "status": "uploaded", "updated_at": "2026-10-09T00:00:00Z",
                "preview_available": False, "source": "文件上传",
            }]

    monkeypatch.setattr("app.data_query.strategy.governance_repository", FakeGovernance())
    result = FileStrategy().prepare(message="列出文件", project_id="p1", metadata={})
    assert result["status"] == "completed"
    assert result["records"][0]["id"] == "asset-1"
    assert "storage_uri" not in result["records"][0]


def test_file_strategy_rejects_cross_project_file_id(monkeypatch):
    class FakeGovernance:
        def get_data(self, asset_id):
            return {"id": asset_id, "project_id": "other", "asset_type": "file"}

    monkeypatch.setattr("app.data_query.strategy.governance_repository", FakeGovernance())
    result = FileStrategy().prepare(
        message="查看文件", project_id="p1", metadata={"file_id": "asset-1"}
    )
    assert result["status"] == "waiting_user"
    assert result["error_code"] == "FILE_NOT_FOUND_OR_FORBIDDEN"


def test_file_strategy_requires_file_signal_for_directory_listing(monkeypatch):
    class FakeGovernance:
        def list_data(self, **kwargs):
            raise AssertionError("an unrelated request must not list project files")

    monkeypatch.setattr("app.data_query.strategy.governance_repository", FakeGovernance())
    result = FileStrategy().prepare(
        message="分析项目范围内矿点附近的道路图层",
        project_id="p1",
        metadata={},
    )

    assert result["status"] == "waiting_user"
    assert result["error_code"] == "FILE_RESOURCE_TYPE_INVALID"


def test_file_strategy_rejects_non_file_resource_type(monkeypatch):
    class FakeGovernance:
        def list_data(self, **kwargs):
            raise AssertionError("a non-file asset must not be listed")

    monkeypatch.setattr("app.data_query.strategy.governance_repository", FakeGovernance())
    result = FileStrategy().prepare(
        message="列出我的附件",
        project_id="p1",
        metadata={"resource_type": "layer"},
    )

    assert result["status"] == "waiting_user"
    assert result["error_code"] == "FILE_RESOURCE_TYPE_INVALID"


def test_file_strategy_returns_bounded_paged_audit(monkeypatch):
    class FakeGovernance:
        def list_data(self, **kwargs):
            return [
                {"id": f"asset-{index}", "name": f"文件{index}", "project_id": "p1"}
                for index in range(5)
            ]

    monkeypatch.setattr("app.data_query.strategy.governance_repository", FakeGovernance())
    result = FileStrategy().prepare(
        message="列出文件", project_id="p1", metadata={"offset": 2, "limit": 2}
    )
    assert result["status"] == "completed"
    assert [item["id"] for item in result["records"]] == ["asset-2", "asset-3"]
    assert result["total"] == 5
    assert result["audit"]["project_id"] == "p1"


def test_explicit_attr_strategy_flags_spatial_conflict():
    class Team:
        def prepare(self, request):
            return {"status": "ready", "intent": {"query_type": "spatial"}}

    class Request:
        strategy = "attr"

    result = AttrStrategy().prepare(Team(), Request())
    assert result["status"] == "waiting_user"
    assert "explicit_strategy_conflict" in result["strategy_decision"]["reason_codes"]
