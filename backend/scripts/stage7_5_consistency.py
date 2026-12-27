"""Re-run technical consistency gates from persisted real report runs."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.reporting.claims import ClaimExtractor, NumericFactValidator  # noqa: E402
from app.reporting.figure_table import TableResolver  # noqa: E402
from app.reporting.registries import (  # noqa: E402
    FactRegistry,
    RegisteredArtifact,
)
from app.reporting.runtime import PostgresReportRuntimeRepository  # noqa: E402
from app.reporting.section_generator import (  # noqa: E402
    ReportContentIR,
    SectionEvidencePackage,
)
from app.reporting.section_validation import (  # noqa: E402
    CrossSectionValidator,
    SectionReview,
)
from app.reporting.validators import (  # noqa: E402
    ArtifactProvenanceValidator,
    CitationValidator,
)

DATABASE_URL = "postgresql+psycopg://postgres@localhost:5432/postgres"
ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_ROOT = ROOT / "runtime" / "stage75" / "evidence"
RUN_FILES = [
    EVIDENCE_ROOT / "stage75-report-slope_stability.json",
    EVIDENCE_ROOT / "stage75-report-project_summary.json",
    EVIDENCE_ROOT / "stage75-report-hidden_hazard_survey.json",
]


def _run_check(path: Path, repository: PostgresReportRuntimeRepository) -> dict[str, Any]:
    evidence = json.loads(path.read_text(encoding="utf-8"))
    run_id = str(evidence["run"]["runId"])
    run = repository.get_run(run_id)
    if run is None:
        raise RuntimeError(f"persisted report run is missing: {run_id}")
    packages = {
        key: SectionEvidencePackage.model_validate(value)
        for key, value in run.input_snapshot.get("packages", {}).items()
    }
    numeric_rates: list[float] = []
    citation_rates: list[float] = []
    figures: list[RegisteredArtifact] = []
    tables = []
    reviews: list[SectionReview] = []
    fact_registry = FactRegistry()
    for package in packages.values():
        fact_registry.register_many(package.project_facts)
        figures.extend([*package.workflow_artifacts, *package.figures])
        tables.extend(package.tables)

    section_results: dict[str, Any] = {}
    extractor = ClaimExtractor()
    for section_run in repository.list_section_runs(run_id):
        if section_run.status != "completed":
            continue
        raw_content = (section_run.output or {}).get("content")
        if not raw_content:
            raise RuntimeError(f"completed section has no persisted IR: {section_run.section_key}")
        content = ReportContentIR.model_validate(raw_content)
        package = packages.get(section_run.section_key)
        if package is None:
            raise RuntimeError(
                "completed section has no persisted package: "
                f"{section_run.section_key}"
            )
        claims = extractor.extract(
            content,
            report_version_id=str(run.input_snapshot.get("report_version_id") or run.id),
            section_id=section_run.section_key,
        ).claims
        numeric = NumericFactValidator().validate(claims, fact_registry)
        citation = CitationValidator().validate(
            package.citations or package.rag_evidence,
            report_id=run.report_id,
            report_version_id=str(run.input_snapshot.get("report_version_id") or run.id),
            section_id=section_run.section_key,
            claims=claims,
        )
        numeric_rates.append(numeric.unsupported_numeric_claim_rate)
        citation_rates.append(citation.invalid_citation_rate)
        section_results[section_run.section_key] = {
            "numeric": numeric.model_dump(mode="json"),
            "citation": citation.model_dump(mode="json"),
        }
        reviews.append(
            SectionReview(
                section_key=section_run.section_key,
                content=content,
                claims=claims,
                facts=package.project_facts,
            )
        )

    artifact_validation = ArtifactProvenanceValidator().validate(
        figures,
        project_id=run.project_id,
    )
    table_results = []
    for raw_table in tables:
        from app.reporting.domain import ReportTable

        table = ReportTable.model_validate(raw_table)
        table_results.append(
            {
                "table_key": table.table_key,
                "status": TableResolver().resolve(table, project_id=run.project_id).status,
                "row_count": len(table.rows),
            }
        )
    known_figures = {
        item.artifact_id
        for item in figures
    } | {
        str(item.metadata.get("figure_key"))
        for item in figures
        if item.metadata.get("figure_key")
    }
    known_tables = {str(item.get("table_key") or item.get("id") or "") for item in tables}
    cross_section = CrossSectionValidator().validate(
        reviews,
        fact_registry,
        known_figure_keys=known_figures,
        known_table_keys=known_tables,
    )
    return {
        "report_type": evidence["report_type"],
        "run_id": run_id,
        "section_count": len(section_results),
        "sections": section_results,
        "unsupported_numeric_claim_rate": max(numeric_rates or [0.0]),
        "invalid_citation_rate": max(citation_rates or [0.0]),
        "artifact_validation": artifact_validation.model_dump(mode="json"),
        "tables": table_results,
        "cross_section": cross_section.model_dump(mode="json"),
        "gates": {
            "numeric_zero": max(numeric_rates or [0.0]) == 0.0,
            "citation_zero": max(citation_rates or [0.0]) == 0.0,
            "artifacts_valid": artifact_validation.valid,
            "tables_valid": all(item["status"] == "resolved" for item in table_results),
            "cross_section_valid": cross_section.valid,
        },
    }


def run() -> dict[str, Any]:
    repository = PostgresReportRuntimeRepository(DATABASE_URL)
    reports = {
        path.stem.removeprefix("stage75-report-"): _run_check(path, repository)
        for path in RUN_FILES
        if path.is_file()
    }
    payload = {
        "reports": reports,
        "overall": all(all(item["gates"].values()) for item in reports.values()),
    }
    output = EVIDENCE_ROOT / "stage15-consistency.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=True, indent=2))
