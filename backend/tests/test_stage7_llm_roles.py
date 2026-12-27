from app.llm.router import ModelRouter
from app.prompts.registry import PromptRegistry


def test_report_roles_are_routed_through_existing_gateway_configuration() -> None:
    router = ModelRouter()

    assert router.select("report_planner").provider == router.select("planner").provider
    assert router.select("report_section_writer").provider == router.select("chat").provider
    assert router.select("report_validator").provider == router.select("tool_reasoner").provider
    assert router.select("report_repair").provider == router.select("planner").provider
    assert router.select("report_summarizer").provider == router.select("synthesizer").provider


def test_report_prompts_are_versioned_and_centralized() -> None:
    registry = PromptRegistry()
    for name in (
        "report_plan",
        "report_section_generate",
        "report_section_repair",
        "report_claim_extract",
        "report_cross_section_validate",
        "report_summary",
    ):
        prompt = registry.get(name, "v1")
        assert "SourceRef" in prompt or "controlled" in prompt
