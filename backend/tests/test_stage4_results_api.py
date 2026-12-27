from fastapi.testclient import TestClient

from app.main import app
from app.tools.real.data_query import DataQueryInput, data_query_tool
from app.tools.schemas import ToolContext

client = TestClient(app)


def test_query_result_summary_and_feature_page_api() -> None:
    result = data_query_tool.run(
        DataQueryInput(
            message="当前地图范围内的所有金矿床",
            map_extent={
                "xmin": 119.9,
                "ymin": 36.9,
                "xmax": 120.2,
                "ymax": 37.2,
            },
        ),
        ToolContext(project_id="project_001", task_id="task_result_api"),
    )
    result_id = result["result_id"]

    summary = client.get(
        f"/api/v1/query-results/{result_id}", params={"project_id": "project_001"}
    )
    assert summary.status_code == 200
    assert summary.json()["data"]["row_count"] == 3

    features = client.get(
        f"/api/v1/query-results/{result_id}/features",
        params={"project_id": "project_001", "offset": 1, "limit": 1},
    )
    assert features.status_code == 200
    assert len(features.json()["data"]["items"]) == 1
