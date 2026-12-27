from app.agent.router.route_rules import fallback_route
from app.mission.resolver import MissionResolution, MissionResolver


def test_simple_capabilities_keep_existing_direct_paths() -> None:
    resolver = MissionResolver()
    assert resolver.resolve("查询项目面积").classification == "direct"
    assert resolver.resolve("查知识库中的泥石流防治要求").classification == "direct"
    assert resolver.resolve("执行已有缓冲区工作流").classification == "single_capability"
    assert resolver.resolve("生成一份正式报告").classification == "single_capability"


def test_cross_domain_request_is_a_mission() -> None:
    resolution = MissionResolver().resolve(
        "先查询监测数据，再查规范，生成风险图件，查询外部隐患系统，最后生成报告"
    )
    assert isinstance(resolution, MissionResolution)
    assert resolution.classification == "mission"
    assert resolution.capability_count >= 4
    assert resolution.cross_system is True
    assert resolution.artifact_dependency is True


def test_human_gate_and_condition_are_structured_signals() -> None:
    resolver = MissionResolver()
    gated = resolver.resolve("如果异常数量大于0，生成图件并等待用户确认后写入外部系统")
    assert gated.classification == "mission"
    assert gated.conditional_branch is True
    assert gated.human_gate is True


def test_route_result_can_be_reused_without_reclassifying_existing_router() -> None:
    route = fallback_route("查询监测数据并查知识库")
    resolution = MissionResolver().resolve("查询监测数据并查知识库", route=route)
    assert resolution.classification == "mission"
    assert set(resolution.capabilities) == {"data.query", "rag.search"}
