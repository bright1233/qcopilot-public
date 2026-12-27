import pytest

from app.llm.exceptions import LLMUnavailableError
from app.reporting.agent_team import ReportSectionAgentTeam
from app.reporting.domain import SourceRef
from app.reporting.planner import ReportSectionPlan
from app.reporting.section_generator import (
    ContentBlock,
    ReportContentIR,
    SectionEvidencePackage,
)
from app.reporting.section_validation import SectionValidationResult, ValidationIssue


def _plan() -> ReportSectionPlan:
    return ReportSectionPlan(
        section_key="overview",
        title="项目概况",
        level=1,
        order_index=1,
        generation_mode="generated",
    )


def _content() -> ReportContentIR:
    source = SourceRef(
        source_type="manual_user_input",
        source_id="approved-note-1",
        permission_context="project:project-1",
    )
    return ReportContentIR(
        section_key="overview",
        title="项目概况",
        blocks=[
            ContentBlock(block_type="heading", text="项目概况"),
            ContentBlock(
                block_type="paragraph",
                text="本章节根据已核验的项目资料编写。",
                source_refs=[source],
            ),
        ],
    )


def _package() -> SectionEvidencePackage:
    return SectionEvidencePackage(
        section_key="overview",
        source_refs=[
            SourceRef(
                source_type="manual_user_input",
                source_id="approved-note-1",
                permission_context="project:project-1",
            )
        ],
    )


def _passed() -> SectionValidationResult:
    return SectionValidationResult(status="passed", valid=True)


@pytest.mark.asyncio
async def test_report_agent_team_runs_writer_reviewer_and_deterministic_gate() -> None:
    async def writer(_: dict):
        return _content()

    async def reviewer(_: dict):
        return {"approved": True, "summary": "章节与证据范围一致", "issues": []}

    team = ReportSectionAgentTeam(
        gateway=object(),
        writer_agent=writer,
        reviewer_agent=reviewer,
        repair_agent=writer,
        validator=lambda *_: _passed(),
    )

    result = await team.generate(
        _plan(),
        _package(),
        run_id="report-run-1",
        project_id="project-1",
    )

    assert result.status == "generated", result.message
    assert result.content is not None
    assert result.quality_report["team"] == "report_section_writer_reviewer_repair"
    assert result.quality_report["repair_attempts"] == 0
    assert len(result.quality_report["section_cache_key"]) == 64


@pytest.mark.asyncio
async def test_report_agent_team_normalizes_template_owned_heading() -> None:
    content = _content().model_copy(
        update={
            "title": "模型改写标题",
            "blocks": [block for block in _content().blocks if block.block_type != "heading"],
        }
    )

    async def writer(_: dict):
        return content

    async def reviewer(_: dict):
        return {"approved": True, "summary": "内容符合验收要求", "issues": []}

    team = ReportSectionAgentTeam(
        gateway=object(),
        writer_agent=writer,
        reviewer_agent=reviewer,
    )

    result = await team.generate(
        _plan(),
        _package(),
        run_id="report-run-heading-normalization",
        project_id="project-1",
    )

    assert result.status == "generated", result.message
    assert result.content is not None
    assert result.content.title == _plan().title
    assert result.content.blocks[0].block_type == "heading"
    assert result.content.blocks[0].text == _plan().title


@pytest.mark.asyncio
async def test_report_agent_team_repairs_until_both_gates_pass() -> None:
    reviewer_calls = 0
    validation_calls = 0
    repair_calls = 0

    async def writer(_: dict):
        return _content()

    async def reviewer(_: dict):
        nonlocal reviewer_calls
        reviewer_calls += 1
        return {
            "approved": reviewer_calls > 1,
            "summary": "reviewed",
            "issues": [] if reviewer_calls > 1 else ["请补足章节总结"],
        }

    async def repair(_: dict):
        nonlocal repair_calls
        repair_calls += 1
        return _content()

    def validator(*_):
        nonlocal validation_calls
        validation_calls += 1
        if validation_calls == 1:
            return SectionValidationResult(
                status="repair",
                valid=False,
                issues=[ValidationIssue(code="style", message="章节结尾需增加总结")],
            )
        return _passed()

    team = ReportSectionAgentTeam(
        gateway=object(),
        max_repairs=2,
        writer_agent=writer,
        reviewer_agent=reviewer,
        repair_agent=repair,
        validator=validator,
    )
    result = await team.generate(
        _plan(),
        _package(),
        run_id="report-run-2",
        project_id="project-1",
    )

    assert result.status == "generated", result.message
    assert result.quality_report["repair_attempts"] == 1
    assert repair_calls == 1
    assert reviewer_calls == 2
    assert validation_calls == 2


@pytest.mark.asyncio
async def test_report_agent_team_stops_after_configured_repair_budget() -> None:
    reviewer_calls = 0

    async def writer(_: dict):
        return _content()

    async def reviewer(_: dict):
        nonlocal reviewer_calls
        reviewer_calls += 1
        return {"approved": False, "summary": "未满足", "issues": ["仍缺总结"]}

    team = ReportSectionAgentTeam(
        gateway=object(),
        max_repairs=1,
        writer_agent=writer,
        reviewer_agent=reviewer,
        repair_agent=writer,
        validator=lambda *_: _passed(),
    )
    result = await team.generate(
        _plan(),
        _package(),
        run_id="report-run-3",
        project_id="project-1",
    )

    assert result.status == "failed"
    assert result.quality_report["repair_attempts"] == 1
    assert reviewer_calls == 2


@pytest.mark.asyncio
async def test_report_agent_team_preserves_retryable_provider_failure() -> None:
    async def unavailable(_: dict):
        raise LLMUnavailableError("provider temporarily unavailable")

    team = ReportSectionAgentTeam(
        gateway=object(),
        max_repairs=0,
        writer_agent=unavailable,
        reviewer_agent=unavailable,
        repair_agent=unavailable,
        validator=lambda *_: _passed(),
    )
    result = await team.generate(
        _plan(),
        _package(),
        run_id="report-run-transient",
        project_id="project-1",
    )

    assert result.status == "failed"
    assert result.error_code == "llm_transient"
