"""Report export, artifact and queue operations for the report facade."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.db.models import ReportArtifact as ReportArtifactRow
from app.db.models import ReportRun as ReportRunRow
from app.db.models import ReportSection as ReportSectionRow
from app.db.models import ReportSectionRun as ReportSectionRunRow
from app.db.models import ReportVersion as ReportVersionRow
from app.platform.jobs.celery_app import celery_app
from app.reporting.artifact_download import validate_artifact_file
from app.reporting.artifact_projection import ArtifactProvenanceRenderer
from app.reporting.assembler import ReportAssembler
from app.reporting.citation_renderer import CitationRenderer
from app.reporting.document_validator import DocumentArtifactValidator
from app.reporting.docx_renderer import DocxRenderer
from app.reporting.domain import (
    ReportTable,
)
from app.reporting.events import PostgresReportEventRepository
from app.reporting.fact_audit import FactAuditRenderer
from app.reporting.figure_table_materializer import (
    FigureArtifactMaterializer,
    TableMaterializer,
)
from app.reporting.pdf_service import PDFConversionService
from app.reporting.planner import ReportPlan
from app.reporting.registries import EvidenceRecord, FactRegistry, RegisteredArtifact
from app.reporting.render_bindings import RenderBindingResolver
from app.reporting.resolvers import ProjectContextResolver
from app.reporting.runtime import (
    PostgresReportRuntimeRepository,
    ReportRuntime,
)
from app.reporting.section_generator import ReportContentIR, SectionEvidencePackage

from .errors import ReportAgentError


class ReportRenderingMixin:
    def export(
        self,
        run_id: str,
        file_format: str,
        *,
        user_id: str | None = None,
        permissions: Sequence[str] = ("admin",),
        _render_on_worker: bool = False,
    ) -> dict[str, Any]:
        if file_format not in {"docx", "pdf"}:
            raise ReportAgentError("only DOCX and PDF are supported", code="invalid_format")
        if file_format == "pdf" and not self.settings.report_pdf_enabled:
            raise ReportAgentError(
                "PDF export is currently disabled; export the DOCX report instead",
                status="waiting_user",
                code="pdf_export_disabled",
            )
        with self.session_factory() as session:
            run = session.get(ReportRunRow, run_id)
            if run is None:
                raise ReportAgentError("report run not found", code="run_not_found")
            version = session.get(ReportVersionRow, run.report_version_id)
            if version is None:
                raise ReportAgentError(
                    "report version not found; export is blocked",
                    code="report_version_not_found",
                )
            if version.report_id != run.report_id:
                raise ReportAgentError(
                    "report version does not belong to report; export is blocked",
                    code="report_version_mismatch",
                )
            plan = ReportPlan.model_validate((run.input_snapshot_json or {}).get("plan", {}))
            section_rows = session.scalars(
                select(ReportSectionRunRow)
                .where(ReportSectionRunRow.report_run_id == run_id)
                .order_by(ReportSectionRunRow.section_key, ReportSectionRunRow.attempt)
            ).all()
            latest = {item.section_key: item for item in section_rows}
            contents = {
                key: ReportContentIR.model_validate((item.output_json or {}).get("content", {}))
                for key, item in latest.items()
                if item.status == "completed" and (item.output_json or {}).get("content")
            }
            if len(contents) != len(plan.sections):
                raise ReportAgentError(
                    "report sections are not all completed; export is waiting",
                    status="waiting_dependency",
                    code="sections_incomplete",
                )
            packages = {
                key: SectionEvidencePackage.model_validate(value)
                for key, value in (run.input_snapshot_json or {}).get("packages", {}).items()
            }
            evidence_records: dict[str, EvidenceRecord] = {}
            fact_registry = FactRegistry()
            for package in packages.values():
                fact_registry.register_many(package.project_facts)
                for record in [*package.rag_evidence, *package.citations]:
                    existing = evidence_records.get(record.citation_id)
                    if existing is not None and existing.model_dump(
                        mode="json"
                    ) != record.model_dump(mode="json"):
                        raise ReportAgentError(
                            f"citation source conflict: {record.citation_id}",
                            status="waiting_source",
                            code="citation_source_conflict",
                        )
                    evidence_records[record.citation_id] = record
            figures: dict[str, RegisteredArtifact] = {}
            artifact_records: list[RegisteredArtifact] = []
            raw_tables: list[ReportTable] = []
            for package in packages.values():
                for artifact in [*package.workflow_artifacts, *package.figures]:
                    artifact_records.append(artifact)
                for artifact in package.figures:
                    figures.setdefault(artifact.artifact_id, artifact)
                for raw_table in package.tables:
                    try:
                        raw_tables.append(ReportTable.model_validate(raw_table))
                    except ValueError as exc:
                        raise ReportAgentError(
                            f"table materialization input is invalid: {exc}",
                            status="waiting_source",
                            code="table_materialization_invalid",
                        ) from exc
            figure_result = FigureArtifactMaterializer().materialize(
                figures.values(), project_id=run.project_id
            )
            if figure_result.status != "resolved":
                raise ReportAgentError(
                    "; ".join(figure_result.errors) or "figure materialization failed",
                    status=figure_result.status,
                    code="figure_materialization_failed",
                )
            table_result = TableMaterializer().materialize(raw_tables, project_id=run.project_id)
            if table_result.status != "resolved":
                raise ReportAgentError(
                    "; ".join(table_result.errors) or "table materialization failed",
                    status=table_result.status,
                    code="table_materialization_failed",
                )
            figures = figure_result.figures
            tables = table_result.tables
            existing_docx = None
            if file_format == "pdf":
                existing_docx = session.scalar(
                    select(ReportArtifactRow)
                    .where(
                        ReportArtifactRow.report_run_id == run_id,
                        ReportArtifactRow.format == "docx",
                        ReportArtifactRow.status == "healthy",
                    )
                    .order_by(ReportArtifactRow.created_at.desc())
                )
            version_id = run.report_version_id
        template_path = self._template_path(plan.template_id)
        definition = self.templates.get(plan.template_id, plan.template_version)
        context_resolution = ProjectContextResolver(
            database_url=self.database_url, settings=self.settings
        ).resolve(
            run.project_id,
            user_id=user_id,
            permissions=permissions,
        )
        if context_resolution.status != "resolved" or context_resolution.context is None:
            status = "waiting_user" if context_resolution.status == "missing" else "failed"
            raise ReportAgentError(
                context_resolution.message or "project context is unavailable",
                status=status,
                code="project_context_unavailable",
            )
        placeholders = self._parser_placeholders(template_path, plan)
        binding_result = RenderBindingResolver().resolve(
            placeholders,
            project_context=context_resolution.context,
            packages=packages,
            template_section_keys={item.section_key for item in plan.sections},
            section_mapping=plan.template_section_mapping,
        )
        if binding_result.status != "resolved":
            unresolved = [
                f"{item.key}: {item.reason}"
                for item in binding_result.records
                if item.status not in {"resolved", "consumed"}
            ]
            raise ReportAgentError(
                "; ".join(unresolved) or "report render bindings are incomplete",
                status=binding_result.status,
                code="render_bindings_incomplete",
            )
        assembly = ReportAssembler().assemble(
            plan,
            contents,
            template=definition,
            cover_bindings=binding_result.bindings,
            cover_source_refs=binding_result.source_refs,
        )
        if assembly.document is None or assembly.status != "assembled":
            raise ReportAgentError("report assembly failed", code="assembly_failed")
        citation_projection = CitationRenderer().project(assembly.document, evidence_records)
        if citation_projection.status != "resolved" or citation_projection.document is None:
            raise ReportAgentError(
                "; ".join(citation_projection.errors) or "citation projection failed",
                status="waiting_source",
                code="citation_projection_failed",
            )
        fact_projection = FactAuditRenderer().audit(citation_projection.document, fact_registry)
        if fact_projection.status != "resolved" or fact_projection.document is None:
            raise ReportAgentError(
                "; ".join(fact_projection.errors) or "numeric fact audit failed",
                status="waiting_source",
                code="numeric_fact_audit_failed",
            )
        artifact_projection = ArtifactProvenanceRenderer().project(
            fact_projection.document, artifact_records
        )
        if artifact_projection.status != "resolved" or artifact_projection.document is None:
            raise ReportAgentError(
                "; ".join(artifact_projection.errors) or "artifact provenance projection failed",
                status="waiting_source",
                code="artifact_projection_failed",
            )
        document = artifact_projection.document
        root = self._report_output_root()
        docx_path = root / f"{run_id}.docx"
        docx_artifact: str
        new_docx_artifact = False
        if (
            existing_docx is not None
            and (existing_path := (existing_docx.provenance_json or {}).get("managed_path"))
            and Path(existing_path).is_file()
        ):
            docx_path = Path(existing_path)
            docx_artifact = existing_docx.artifact_id
        else:
            docx_result = DocxRenderer().render(
                template_path,
                document,
                docx_path,
                bindings=binding_result.bindings,
                figures=figures,
                tables=tables,
                allow_unresolved_placeholders=False,
                compile_template_body=True,
                consumed_placeholders=binding_result.consumed_keys,
            )
            if docx_result.status != "success":
                raise ReportAgentError(
                    "; ".join(docx_result.errors) or "DOCX rendering failed",
                    code="docx_render_failed",
                )
            docx_artifact = ""
            new_docx_artifact = True
        validation = DocumentArtifactValidator().validate(
            docx_path,
            expected_citation_ids=citation_projection.citation_ids,
            expected_fact_ids=fact_projection.fact_ids,
            expected_artifact_ids=artifact_projection.artifact_ids,
        )
        if validation.status != "valid":
            raise ReportAgentError(
                "; ".join(validation.errors) or "final DOCX validation failed",
                code="docx_validation_failed",
            )
        if new_docx_artifact:
            docx_artifact = self._save_artifact(
                run_id,
                version_id,
                docx_path,
                "docx",
                "document",
                {
                    "renderer": "stage7",
                    "validation": validation.model_dump(mode="json"),
                },
            )
        if file_format == "docx":
            return {
                "runId": run_id,
                "format": "docx",
                "status": "success",
                "artifactId": docx_artifact,
            }
        if not _render_on_worker:
            return self._enqueue_pdf_render(
                run_id,
                docx_artifact,
                user_id=user_id,
                permissions=permissions,
            )
        pdf_path = root / f"{run_id}.pdf"
        pdf_result = PDFConversionService().convert(docx_path, pdf_path)
        if pdf_result.status != "success":
            PostgresReportRuntimeRepository(self.database_url).update_run(
                run_id,
                status="docx_ready_pdf_failed",
                current_stage="rendering_pdf",
                output_artifacts_json={"docx": docx_artifact},
                error_code="pdf_conversion_failed",
                error_message=pdf_result.error,
            )
            return {
                "runId": run_id,
                "format": "pdf",
                "status": "docx_ready_pdf_failed",
                "docxArtifactId": docx_artifact,
                "error": pdf_result.error,
            }
        pdf_artifact = self._save_artifact(
            run_id, version_id, pdf_path, "pdf", "document", {"renderer": pdf_result.adapter}
        )
        PostgresReportRuntimeRepository(self.database_url).update_run(
            run_id,
            output_artifacts_json={"docx": docx_artifact, "pdf": pdf_artifact},
        )
        return {"runId": run_id, "format": "pdf", "status": "success", "artifactId": pdf_artifact}

    def download_artifact(
        self,
        run_id: str,
        artifact_id: str,
        *,
        user_id: str | None = None,
        permissions: Sequence[str] = ("admin",),
    ) -> dict[str, Any]:
        with self.session_factory() as session:
            run = session.get(ReportRunRow, run_id)
            if run is None:
                raise ReportAgentError("report run not found", code="run_not_found")
            artifact = session.scalar(
                select(ReportArtifactRow).where(
                    ReportArtifactRow.report_run_id == run_id,
                    ReportArtifactRow.artifact_id == artifact_id,
                    ReportArtifactRow.status == "healthy",
                )
            )
            if artifact is None:
                raise ReportAgentError(
                    "healthy report artifact not found",
                    status="missing",
                    code="artifact_not_found",
                )
            project_id = run.project_id
            managed_path = str((artifact.provenance_json or {}).get("managed_path") or "")
            expected_checksum = str((artifact.provenance_json or {}).get("checksum") or "")
            expected_size = (artifact.provenance_json or {}).get("size_bytes")
        context = ProjectContextResolver(
            database_url=self.database_url, settings=self.settings
        ).resolve(
            project_id,
            user_id=user_id,
            permissions=permissions,
        )
        if context.status == "forbidden":
            raise ReportAgentError(
                context.message or "project access denied",
                status="failed",
                code="project_forbidden",
            )
        if context.status != "resolved":
            raise ReportAgentError(
                context.message or "project source is unavailable",
                status="failed",
                code="project_source_failed",
            )
        validation = validate_artifact_file(
            managed_path,
            allowed_root=self._report_output_root(),
            expected_checksum=expected_checksum,
            expected_size=expected_size,
        )
        if validation.status != "valid":
            raise ReportAgentError(
                "; ".join(validation.errors) or "artifact validation failed",
                code="artifact_validation_failed",
            )
        extension = artifact.format.lower().lstrip(".")
        media_types = {
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "pdf": "application/pdf",
        }
        return {
            "path": validation.path,
            "filename": f"{run_id}.{extension}",
            "media_type": media_types.get(extension, "application/octet-stream"),
            "artifact_id": artifact.artifact_id,
            "checksum": validation.checksum,
        }

    def _runtime(self) -> ReportRuntime:
        return ReportRuntime(
            PostgresReportRuntimeRepository(self.database_url),
            PostgresReportEventRepository(self.database_url),
        )

    def _enqueue_pdf_render(
        self,
        run_id: str,
        docx_artifact: str,
        *,
        user_id: str | None,
        permissions: Sequence[str],
    ) -> dict[str, Any]:
        """Run PDF conversion on the dedicated LibreOffice queue.

        DOCX assembly remains in the report service, while the optional PDF
        stage is isolated to ``report.render``.  A failed queue or conversion
        preserves the healthy DOCX and records an explicit terminal state.
        """

        queue = self.settings.celery_report_render_queue
        try:
            with celery_app.connection_for_write() as connection:
                connection.ensure_connection(max_retries=0)
            inspector = celery_app.control.inspect(timeout=1)
            if not (inspector.ping() or {}):
                raise RuntimeError("report PDF worker is unavailable")
            queues = inspector.active_queues() or {}
            if not any(
                item.get("name") == queue
                for worker_queues in queues.values()
                for item in worker_queues
            ):
                raise RuntimeError(f"no worker consumes queue {queue}")
            result = celery_app.send_task(
                "qcopilot.report.render_pdf",
                args=[run_id, user_id, list(permissions)],
                queue=queue,
                task_id=f"report_pdf_{uuid4().hex}",
            )
            rendered = result.get(timeout=self.settings.pdf_conversion_timeout_seconds + 30)
            if not isinstance(rendered, dict):
                raise RuntimeError("PDF worker returned an invalid result")
            return rendered
        except Exception as exc:  # noqa: BLE001 - explicit optional-stage failure
            error = str(exc) or type(exc).__name__
            PostgresReportRuntimeRepository(self.database_url).update_run(
                run_id,
                status="docx_ready_pdf_failed",
                current_stage="rendering_pdf",
                output_artifacts_json={"docx": docx_artifact},
                error_code="pdf_queue_failed",
                error_message=error,
            )
            return {
                "runId": run_id,
                "format": "pdf",
                "status": "docx_ready_pdf_failed",
                "docxArtifactId": docx_artifact,
                "error": error,
            }

    def _enqueue(self, run_id: str, packages: dict[str, dict[str, Any]]) -> str:
        app = celery_app
        try:
            with app.connection_for_write() as connection:
                connection.ensure_connection(max_retries=0)
            inspector = app.control.inspect(timeout=1)
            if not (inspector.ping() or {}):
                raise RuntimeError("report worker is unavailable")
            queues = inspector.active_queues() or {}
            if not any(
                queue.get("name") == self.settings.celery_report_queue
                for worker_queues in queues.values()
                for queue in worker_queues
            ):
                raise RuntimeError(f"no worker consumes queue {self.settings.celery_report_queue}")
            result = app.send_task(
                "qcopilot.report.generate",
                args=[run_id, packages],
                queue=self.settings.celery_report_queue,
                task_id=f"report_{uuid4().hex}",
            )
            return str(result.id)
        except Exception as exc:  # noqa: BLE001 - queue failure is explicit
            raise ReportAgentError(
                f"report queue unavailable: {exc}", status="failed", code="queue_unavailable"
            ) from exc

    @staticmethod
    def _status_label(status: str) -> str:
        return {
            "planning": "规划中",
            "generating": "进行中",
            "waiting_dependency": "等待依赖",
            "waiting_user": "等待用户",
            "paused": "已暂停",
            "completed": "已完成",
            "failed": "失败",
            "cancelled": "已取消",
            "docx_ready_pdf_failed": "DOCX 已完成 / PDF 失败",
        }.get(status, status)

    @staticmethod
    def _section_detail(
        section: ReportSectionRow, run: ReportSectionRunRow | None
    ) -> dict[str, Any]:
        output = (run.output_json or {}) if run else {}
        refs = []
        for item in output.get("source_refs", []):
            if isinstance(item, dict) and item.get("source_id"):
                refs.append(f"{item.get('source_type', 'source')}:{item['source_id']}")
        return {
            "sectionKey": section.section_key,
            "title": section.title,
            "status": run.status if run else section.status,
            "progress": float(run.progress) if run else 0,
            "attempt": run.attempt if run else 0,
            "manualOverride": bool(section.manual_override),
            "sourceRefs": refs,
        }

    def _template_path(self, template_id: str) -> Path:
        filename = f"{template_id.removeprefix('system_')}_v1.docx"
        path = Path(__file__).parent / "seed_templates" / filename
        if not path.is_file():
            raise ReportAgentError(
                f"approved DOCX template is missing: {template_id}",
                code="template_file_missing",
            )
        return path

    @staticmethod
    def _parser_placeholders(template_path: Path, plan: ReportPlan) -> list[Any]:
        from app.reporting.template_parser import DocxTemplateParser

        return (
            DocxTemplateParser()
            .parse_file(
                template_path,
                template_id=plan.template_id,
                version=plan.template_version,
                report_type=plan.report_type,
            )
            .placeholders
        )

    def _report_output_root(self) -> Path:
        if self.settings.workflow_artifact_root:
            root = Path(self.settings.workflow_artifact_root) / "reports"
        else:
            root = Path(__file__).resolve().parents[3] / "runtime" / "stage7" / "reports"
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _save_artifact(
        self,
        run_id: str,
        version_id: str,
        path: Path,
        file_format: str,
        artifact_type: str,
        metadata: dict[str, Any],
    ) -> str:
        artifact_id = f"report_artifact_{uuid4().hex[:16]}"
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.session_factory() as session:
            session.add(
                ReportArtifactRow(
                    id=f"report_artifact_record_{uuid4().hex[:16]}",
                    report_run_id=run_id,
                    report_version_id=version_id,
                    artifact_id=artifact_id,
                    artifact_type=artifact_type,
                    format=file_format,
                    storage_uri=f"report-artifact://{artifact_id}",
                    status="healthy",
                    temporary=False,
                    provenance_json={
                        **metadata,
                        "managed_path": str(path),
                        "checksum": checksum,
                        "size_bytes": path.stat().st_size,
                        "report_run_id": run_id,
                    },
                    created_at=datetime.now(UTC),
                )
            )
            session.commit()
        return artifact_id
