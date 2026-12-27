from app.data_query.results import QueryResultStore
from app.tools.real.data_query import DataQueryInput, data_query_tool
from app.tools.schemas import ToolContext


def test_real_data_query_tool_persists_bounded_query_result() -> None:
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
        ToolContext(project_id="project_001", task_id="task_result_test"),
    )
    assert result["status"] == "completed"
    assert result["total_returned"] == 3
    assert result["spatial"]["geometry_type"] == "Point"
    assert result["spatial"]["feature_endpoint"].endswith(
        f"{result['result_id']}/features"
    )

    store = QueryResultStore("postgresql+psycopg://postgres@localhost:5432/postgres")
    features = store.features(
        result["result_id"],
        project_id="project_001",
        offset=1,
        limit=1,
    )
    assert len(features) == 1
    assert features[0]["id"] in {"dep_001", "dep_002", "dep_003"}


def test_agent_query_requires_confirmation_and_reuses_plan_hash() -> None:
    context = ToolContext(
        project_id="project_001",
        task_id="task_query_confirmation",
        metadata={"query_confirmation_required": True},
    )
    params = DataQueryInput(
        message="当前地图范围内的所有金矿床",
        map_extent={
            "xmin": 119.9,
            "ymin": 36.9,
            "xmax": 120.2,
            "ymax": 37.2,
        },
    )
    prepared = data_query_tool.run(params, context)
    assert prepared["status"] == "waiting_user"
    assert prepared["requires_confirmation"] is True
    assert prepared["plan_hash"]

    completed = data_query_tool.run(
        params.model_copy(update={"confirmed_plan_hash": prepared["plan_hash"]}),
        context,
    )
    assert completed["status"] == "completed"
    assert completed["total_returned"] == 3
