"""Controlled source resolvers used by the Stage 7 report pipeline.

The resolvers are deliberately small boundaries around the existing Stage 4,
Stage 5 and Stage 6 services.  They return a resolution state instead of
turning missing data into prose.  A report generator may consume a resolved
source, wait for a user/dependency, or stop with an explicit error; it may not
invent a source reference.
"""

from __future__ import annotations

import hashlib
import inspect
import re
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import (
    DataAsset,
    KnowledgeBase,
    KnowledgeDocument,
    Layer,
    Project,
    ProjectMember,
)
from app.db.session import build_engine
from app.rag.storage import FileStorage
from app.reporting.domain import DomainModel, SourceRef
from app.workflow.artifacts import ArtifactStore
from app.workflow.persistence import WorkflowPersistence

ResolutionStatus = Literal[
    "resolved",
    "missing",
    "forbidden",
    "waiting_user",
    "waiting_dependency",
    "broken",
    "failed",
]


class ProjectContext(DomainModel):
    """Project-scoped metadata and source inventory loaded from PostgreSQL."""

    project_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    status: str = "active"
    metadata: dict[str, Any] = Field(default_factory=dict)
    layers: list[dict[str, Any]] = Field(default_factory=list)
    data_assets: list[dict[str, Any]] = Field(default_factory=list)
    knowledge_bases: list[dict[str, Any]] = Field(default_factory=list)
    project_files: list[dict[str, Any]] = Field(default_factory=list)
    workflow_artifacts: list[dict[str, Any]] = Field(default_factory=list)
    source_refs: list[SourceRef] = Field(default_factory=list)


class ProjectContextResolution(DomainModel):
    status: Literal["resolved", "missing", "forbidden", "failed"]
    context: ProjectContext | None = None
    source_refs: list[SourceRef] = Field(default_factory=list)
    message: str = ""


class DataResolution(DomainModel):
    status: Literal["resolved", "missing", "waiting_user", "failed"]
    result: dict[str, Any] = Field(default_factory=dict)
    source_ref: SourceRef | None = None
    message: str = ""
    warnings: list[str] = Field(default_factory=list)


class RAGEvidenceResolution(DomainModel):
    status: Literal["resolved", "missing", "waiting_user", "failed"]
    query: str = ""
    answer: str = ""
    evidences: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    source_refs: list[SourceRef] = Field(default_factory=list)
    message: str = ""
    warnings: list[str] = Field(default_factory=list)


class WorkflowArtifactResolution(DomainModel):
    status: Literal[
        "resolved",
        "missing",
        "forbidden",
        "waiting_dependency",
        "broken",
        "failed",
    ]
    artifact: dict[str, Any] = Field(default_factory=dict)
    source_ref: SourceRef | None = None
    managed_path: str | None = None
    message: str = ""


class ExistingFileResolution(DomainModel):
    status: Literal["resolved", "missing", "forbidden", "broken", "failed"]
    file_id: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    content: bytes | None = None
    source_ref: SourceRef | None = None
    message: str = ""


ProjectLoader = Callable[[str, str | None, Sequence[str]], ProjectContext | None]
DataHandler = Callable[[dict[str, Any], Any], dict[str, Any] | Awaitable[dict[str, Any]]]
RAGHandler = Callable[[dict[str, Any], Any], dict[str, Any] | Awaitable[dict[str, Any]]]
ArtifactLoader = Callable[[str, str], dict[str, Any] | None]
ArtifactLister = Callable[[str], list[dict[str, Any]]]


class ProjectContextResolver:
    """Resolve only project-owned metadata and inventories.

    A loader can be injected for deterministic unit tests.  The normal path
    uses the configured PostgreSQL repository and never creates an in-memory
    project when a row is absent.
    """

    def __init__(
        self,
        *,
        database_url: str | None = None,
        loader: ProjectLoader | None = None,
        workflow_persistence: WorkflowPersistence | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.database_url = database_url or self.settings.database_url
        self.loader = loader
        self.workflow_persistence = workflow_persistence
        self._session_factory: sessionmaker | None = None

    def resolve(
        self,
        project_id: str | None,
        *,
        user_id: str | None = None,
        permissions: Sequence[str] = (),
    ) -> ProjectContextResolution:
        if not project_id:
            return ProjectContextResolution(status="missing", message="project_id is required")
        try:
            if self.loader is not None:
                context = self.loader(project_id, user_id, permissions)
            else:
                context = self._load_from_database(project_id, user_id, permissions)
        except PermissionError as exc:
            return ProjectContextResolution(status="forbidden", message=str(exc))
        except Exception as exc:  # noqa: BLE001 - source failure is an explicit resolution state
            return ProjectContextResolution(
                status="failed", message=f"project source failed: {exc}"
            )
        if context is None:
            return ProjectContextResolution(
                status="missing", message=f"project not found: {project_id}"
            )
        return ProjectContextResolution(
            status="resolved",
            context=context,
            source_refs=context.source_refs,
        )

    def _load_from_database(
        self,
        project_id: str,
        user_id: str | None,
        permissions: Sequence[str],
    ) -> ProjectContext | None:
        session_factory = self._get_session_factory()
        with session_factory() as session:
            project = session.get(Project, project_id)
            if project is None:
                return None
            if not self._authorized(session, project_id, user_id, permissions):
                raise PermissionError(f"project access denied: {project_id}")
            layers = session.scalars(
                select(Layer).where(Layer.project_id == project_id).order_by(Layer.id)
            ).all()
            data_assets = session.scalars(
                select(DataAsset).where(DataAsset.project_id == project_id).order_by(DataAsset.id)
            ).all()
            knowledge_bases = session.scalars(
                select(KnowledgeBase)
                .where(KnowledgeBase.project_id == project_id)
                .order_by(KnowledgeBase.id)
            ).all()
            documents = session.scalars(
                select(KnowledgeDocument)
                .where(KnowledgeDocument.project_id == project_id)
                .order_by(KnowledgeDocument.id)
            ).all()

            source_ref = SourceRef(
                source_type="project_metadata",
                source_id=project_id,
                locator=f"projects/{project_id}",
                permission_context=f"project:{project_id}",
            )
            workflow_artifacts = self._workflow_artifacts(project_id)
            return ProjectContext(
                project_id=project.id,
                name=project.name,
                description=project.description,
                status=project.status,
                metadata=project.metadata_json or {},
                layers=[
                    {
                        "id": item.id,
                        "name": item.name,
                        "layer_type": item.layer_type,
                        "visible": item.visible,
                        "metadata": item.metadata_json or {},
                    }
                    for item in layers
                ],
                data_assets=[
                    {
                        "id": item.id,
                        "name": item.name,
                        "asset_type": item.asset_type,
                        "source": item.source,
                        "status": item.status,
                        "metadata": item.metadata_json or {},
                    }
                    for item in data_assets
                ],
                knowledge_bases=[
                    {
                        "id": item.id,
                        "name": item.name,
                        "status": item.status,
                        "scope_type": item.scope_type,
                        "document_count": item.document_count,
                    }
                    for item in knowledge_bases
                ],
                project_files=[
                    {
                        "file_id": item.file_id,
                        "document_id": item.id,
                        "file_name": item.file_name,
                        "file_type": item.file_type,
                        "mime_type": item.mime_type,
                        "file_size": item.file_size,
                        "file_hash": item.file_hash,
                        "title": item.title,
                        "status": item.status,
                        "metadata": item.metadata_json or {},
                    }
                    for item in documents
                ],
                workflow_artifacts=workflow_artifacts,
                source_refs=[source_ref],
            )

    def _workflow_artifacts(self, project_id: str) -> list[dict[str, Any]]:
        if self.workflow_persistence is None:
            return []
        result: list[dict[str, Any]] = []
        for snapshot in self.workflow_persistence.list_run_snapshots(project_id):
            result.extend(snapshot.get("artifacts", []))
        return result

    def _get_session_factory(self) -> sessionmaker:
        if self._session_factory is None:
            engine = build_engine(self.database_url)
            self._session_factory = sessionmaker(
                bind=engine,
                autoflush=False,
                autocommit=False,
                expire_on_commit=False,
            )
        return self._session_factory

    @staticmethod
    def _authorized(
        session: Any,
        project_id: str,
        user_id: str | None,
        permissions: Sequence[str],
    ) -> bool:
        if not user_id or "admin" in permissions or "project:*" in permissions:
            return True
        if f"project:{project_id}" in permissions:
            return True
        member = session.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == user_id,
            )
        )
        return member is not None


class DataResolver:
    """Call the real ``data.query`` boundary and preserve its result ID."""

    def __init__(self, handler: DataHandler | None = None) -> None:
        if handler is None:
            from app.tools.real.data_query import data_query_handler

            handler = data_query_handler
        self.handler = handler

    async def resolve(
        self,
        query: str | dict[str, Any],
        *,
        project_id: str | None,
        user_id: str | None,
        task_id: str,
        conversation_id: str | None = None,
        permissions: Sequence[str] = (),
        metadata: dict[str, Any] | None = None,
    ) -> DataResolution:
        params = dict(query) if isinstance(query, dict) else {"message": query}
        message = str(params.get("message") or "").strip()
        if not message:
            return DataResolution(
                status="waiting_user",
                message="data.query requires a real query message",
            )
        params.setdefault("project_id", project_id)
        from app.tools.schemas import ToolContext

        context = ToolContext(
            user_id=user_id,
            project_id=project_id,
            conversation_id=conversation_id,
            task_id=task_id,
            permissions=list(permissions),
            metadata=dict(metadata or {}),
        )
        try:
            raw = self.handler(params, context)
            result = await raw if inspect.isawaitable(raw) else raw
        except Exception as exc:  # noqa: BLE001 - source failure is report-visible
            return DataResolution(status="failed", message=f"data.query failed: {exc}")
        status = str(result.get("status", ""))
        if status == "waiting_user":
            return DataResolution(
                status="waiting_user",
                result=result,
                message=str(result.get("question") or "data.query needs more information"),
            )
        result_id = str(result.get("result_id") or "").strip()
        if status != "completed" or not result_id:
            return DataResolution(
                status="failed" if status else "missing",
                result=result,
                message="data.query returned no persisted result_id",
                warnings=[str(item) for item in result.get("warnings", [])],
            )
        return DataResolution(
            status="resolved",
            result=result,
            source_ref=SourceRef(
                source_type="data_query",
                source_id=result_id,
                locator=f"/api/v1/query-results/{result_id}",
                permission_context=f"project:{project_id}" if project_id else None,
                metadata={
                    "query_type": result.get("query_type"),
                    "total_returned": result.get("total_returned"),
                },
            ),
            warnings=[str(item) for item in result.get("warnings", [])],
        )


class RAGEvidenceResolver:
    """Call the real ``rag.search`` boundary and retain actual citations."""

    def __init__(self, handler: RAGHandler | None = None) -> None:
        if handler is None:
            from app.tools.real.rag_search import rag_search_handler

            handler = rag_search_handler
        self.handler = handler

    async def resolve(
        self,
        query: str,
        *,
        project_id: str | None,
        user_id: str | None,
        task_id: str,
        conversation_id: str | None = None,
        permissions: Sequence[str] = (),
        knowledge_base_ids: Sequence[str] = (),
    ) -> RAGEvidenceResolution:
        if not query.strip():
            return RAGEvidenceResolution(
                status="waiting_user",
                message="rag.search requires a query",
            )
        from app.tools.schemas import ToolContext

        context = ToolContext(
            user_id=user_id,
            project_id=project_id,
            conversation_id=conversation_id,
            task_id=task_id,
            permissions=list(permissions),
        )
        params: dict[str, Any] = {
            "query": query,
            "project_id": project_id,
            "knowledge_base_ids": list(knowledge_base_ids),
        }
        try:
            raw = self.handler(params, context)
            result = await raw if inspect.isawaitable(raw) else raw
        except Exception as exc:  # noqa: BLE001 - source failure is report-visible
            return RAGEvidenceResolution(
                status="failed",
                query=query,
                message=f"rag.search failed: {exc}",
            )
        evidences = [dict(item) for item in result.get("evidences", []) if isinstance(item, dict)]
        citations = [dict(item) for item in result.get("citations", []) if isinstance(item, dict)]
        if not evidences or not citations:
            return RAGEvidenceResolution(
                status="missing",
                query=str(result.get("query") or query),
                answer=str(result.get("answer") or ""),
                evidences=evidences,
                citations=citations,
                message="rag.search returned no citable evidence",
                warnings=[*map(str, result.get("warnings", [])), "no_citable_evidence"],
            )
        source_refs: list[SourceRef] = []
        for citation in citations:
            citation_id = str(citation.get("citation_id") or "").strip()
            document_id = str(citation.get("document_id") or "").strip()
            if not citation_id or not document_id:
                return RAGEvidenceResolution(
                    status="failed",
                    query=str(result.get("query") or query),
                    evidences=evidences,
                    citations=citations,
                    message=(
                        "rag.search returned a citation without a stable citation_id/document_id"
                    ),
                )
            source_refs.append(
                SourceRef(
                    source_type="rag_evidence",
                    source_id=citation_id,
                    locator=f"{document_id}#p{citation.get('page_start') or 'unknown'}",
                    source_version=str(citation.get("source_version") or "") or None,
                    permission_context=f"project:{project_id}" if project_id else None,
                    metadata={
                        "document_id": document_id,
                        "document_title": citation.get("document_title"),
                        "chunk_id": citation.get("chunk_id"),
                        "page_start": citation.get("page_start"),
                        "page_end": citation.get("page_end"),
                    },
                )
            )
        return RAGEvidenceResolution(
            status="resolved",
            query=str(result.get("query") or query),
            answer=str(result.get("answer") or ""),
            evidences=evidences,
            citations=citations,
            source_refs=source_refs,
            warnings=[str(item) for item in result.get("warnings", [])],
        )


class WorkflowArtifactResolver:
    """Resolve and verify artifacts produced by Stage 6 Workflow Engine."""

    def __init__(
        self,
        *,
        database_url: str | None = None,
        persistence: WorkflowPersistence | None = None,
        artifact_store: ArtifactStore | None = None,
        loader: ArtifactLoader | None = None,
        lister: ArtifactLister | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.database_url = database_url or self.settings.database_url
        self.persistence = persistence
        self.artifact_store = artifact_store or ArtifactStore(
            Path(self.settings.workflow_artifact_root)
            if self.settings.workflow_artifact_root
            else None
        )
        self.loader = loader
        self.lister = lister

    def resolve(
        self,
        artifact_id: str | None,
        *,
        project_id: str | None,
        expected_type: str | None = None,
    ) -> WorkflowArtifactResolution:
        if not artifact_id:
            return WorkflowArtifactResolution(
                status="waiting_dependency", message="workflow artifact is required"
            )
        if not project_id:
            return WorkflowArtifactResolution(status="missing", message="project_id is required")
        try:
            artifact = self._load(artifact_id, project_id)
        except Exception as exc:  # noqa: BLE001 - source failure is report-visible
            return WorkflowArtifactResolution(
                status="failed", message=f"artifact source failed: {exc}"
            )
        if artifact is None:
            return WorkflowArtifactResolution(
                status="missing", message=f"artifact not found: {artifact_id}"
            )
        if expected_type and artifact.get("artifact_type") != expected_type:
            return WorkflowArtifactResolution(
                status="broken",
                artifact=artifact,
                message=f"artifact type mismatch: expected {expected_type}",
            )
        if artifact.get("project_id") != project_id:
            return WorkflowArtifactResolution(
                status="forbidden", message="artifact project mismatch"
            )
        storage_uri = str(artifact.get("storage_uri") or "")
        if storage_uri != f"artifact://{artifact_id}":
            return WorkflowArtifactResolution(
                status="broken", artifact=artifact, message="artifact storage URI is not managed"
            )
        try:
            managed_path = self.artifact_store.path_for_external(artifact_id)
            self._verify_file(managed_path, artifact)
        except (FileNotFoundError, OSError, ValueError) as exc:
            return WorkflowArtifactResolution(
                status="broken", artifact=artifact, message=f"artifact recovery failed: {exc}"
            )
        workflow_run_id = str(artifact.get("workflow_run_id") or "")
        node_run_id = str(artifact.get("node_run_id") or "")
        return WorkflowArtifactResolution(
            status="resolved",
            artifact=artifact,
            managed_path=str(managed_path),
            source_ref=SourceRef(
                source_type="workflow_artifact",
                source_id=artifact_id,
                locator=f"workflow/{workflow_run_id}/node/{node_run_id}",
                source_version=str(artifact.get("workflow_version") or "") or None,
                permission_context=f"project:{project_id}",
                metadata={
                    "artifact_type": artifact.get("artifact_type"),
                    "format": artifact.get("format"),
                    "checksum": artifact.get("checksum"),
                    "layer_id": artifact.get("layer_id"),
                },
            ),
        )

    def list_available(self, *, project_id: str) -> list[WorkflowArtifactResolution]:
        if self.lister is not None:
            artifacts = self.lister(project_id)
        elif self.persistence is not None:
            artifacts = [
                artifact
                for snapshot in self.persistence.list_run_snapshots(project_id)
                for artifact in snapshot.get("artifacts", [])
            ]
        else:
            persistence = WorkflowPersistence(self.database_url)
            artifacts = [
                artifact
                for snapshot in persistence.list_run_snapshots(project_id)
                for artifact in snapshot.get("artifacts", [])
            ]
        return [
            self.resolve(str(item.get("id") or ""), project_id=project_id) for item in artifacts
        ]

    def _load(self, artifact_id: str, project_id: str) -> dict[str, Any] | None:
        if self.loader is not None:
            return self.loader(artifact_id, project_id)
        persistence = self.persistence or WorkflowPersistence(self.database_url)
        return persistence.get_artifact(artifact_id, project_id=project_id)

    @staticmethod
    def _verify_file(path: Path, artifact: dict[str, Any]) -> None:
        if not path.is_file():
            raise FileNotFoundError(path)
        expected_size = artifact.get("size_bytes")
        if expected_size is not None and path.stat().st_size != int(expected_size):
            raise ValueError("artifact size checksum mismatch")
        expected_checksum = str(artifact.get("checksum") or "").strip()
        if expected_checksum:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != expected_checksum:
                raise ValueError("artifact checksum mismatch")


class ExistingFileResolver:
    """Resolve project files by opaque file ID through an approved storage API."""

    _FILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")

    def __init__(self, storage: FileStorage | None = None) -> None:
        self.storage = storage

    def resolve(
        self,
        file_id: str | None,
        *,
        project_context: ProjectContext | None,
    ) -> ExistingFileResolution:
        if not file_id or not self._FILE_ID.fullmatch(file_id):
            return ExistingFileResolution(
                status="forbidden", message="file_id must be an opaque project file ID"
            )
        if project_context is None:
            return ExistingFileResolution(
                status="missing", file_id=file_id, message="project context is required"
            )
        record = next(
            (item for item in project_context.project_files if item.get("file_id") == file_id),
            None,
        )
        if record is None:
            return ExistingFileResolution(
                status="missing", file_id=file_id, message="file is not in this project"
            )
        if self.storage is None:
            return ExistingFileResolution(
                status="failed",
                file_id=file_id,
                metadata=record,
                message="no approved file storage is configured",
            )
        try:
            content = self.storage.get(file_id)
        except FileNotFoundError:
            return ExistingFileResolution(
                status="missing",
                file_id=file_id,
                metadata=record,
                message="file content is missing",
            )
        expected_hash = str(record.get("file_hash") or record.get("checksum") or "").strip()
        if expected_hash and hashlib.sha256(content).hexdigest() != expected_hash:
            return ExistingFileResolution(
                status="broken", file_id=file_id, metadata=record, message="file checksum mismatch"
            )
        return ExistingFileResolution(
            status="resolved",
            file_id=file_id,
            metadata=record,
            content=content,
            source_ref=SourceRef(
                source_type="project_file",
                source_id=file_id,
                locator=f"project/{project_context.project_id}/file/{file_id}",
                permission_context=f"project:{project_context.project_id}",
                metadata={
                    "document_id": record.get("document_id"),
                    "file_name": record.get("file_name"),
                    "file_hash": expected_hash,
                },
            ),
        )
