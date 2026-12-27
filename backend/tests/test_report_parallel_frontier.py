import asyncio

import pytest

from app.core.config import settings
from app.reporting import celery_tasks
from app.reporting.planner import ReportSectionPlan
from app.reporting.section_generator import SectionEvidencePackage, SectionGenerationResult


@pytest.mark.asyncio
async def test_independent_report_sections_generate_with_bounded_parallelism(monkeypatch) -> None:
    monkeypatch.setattr(settings, "report_section_concurrency", 2)
    active = 0
    maximum_active = 0

    async def fake_generate(plan, package, **_kwargs):
        nonlocal active, maximum_active
        active += 1
        maximum_active = max(maximum_active, active)
        await asyncio.sleep(0.01)
        active -= 1
        return SectionGenerationResult(status="failed", message=plan.section_key)

    monkeypatch.setattr(celery_tasks, "_generate_section", fake_generate)
    sections = [
        (
            f"section-{index}",
            ReportSectionPlan(
                section_key=f"section-{index}",
                title=f"章节 {index}",
                level=1,
                order_index=index,
                generation_mode="generated",
            ),
            SectionEvidencePackage(section_key=f"section-{index}"),
        )
        for index in range(3)
    ]

    results = await celery_tasks._generate_section_frontier(
        sections,
        run_id="report-run",
        report_id="report",
        report_version_id="version",
        project_id="project",
    )

    assert [item[0] for item in results] == ["section-0", "section-1", "section-2"]
    assert maximum_active == 2


def test_report_agent_team_rollout_requires_flag_and_uses_stable_cohort(monkeypatch) -> None:
    monkeypatch.setattr(settings, "report_agent_team_enabled", False)
    monkeypatch.setattr(settings, "report_agent_team_rollout_percentage", 100)
    assert not celery_tasks._report_agent_team_enabled(project_id="p1", report_id="r1")

    monkeypatch.setattr(settings, "report_agent_team_enabled", True)
    monkeypatch.setattr(settings, "report_agent_team_rollout_percentage", 0)
    assert not celery_tasks._report_agent_team_enabled(project_id="p1", report_id="r1")

    monkeypatch.setattr(settings, "report_agent_team_rollout_percentage", 100)
    assert celery_tasks._report_agent_team_enabled(project_id="p1", report_id="r1")

    monkeypatch.setattr(settings, "report_agent_team_rollout_percentage", 30)
    assignment = celery_tasks._report_agent_team_enabled(project_id="p1", report_id="r1")
    assert celery_tasks._report_agent_team_enabled(project_id="p1", report_id="r1") is assignment
