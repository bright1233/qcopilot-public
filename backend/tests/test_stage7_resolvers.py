from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

from app.reporting.resolvers import (
    DataResolver,
    ExistingFileResolver,
    ProjectContext,
    ProjectContextResolver,
    RAGEvidenceResolver,
    WorkflowArtifactResolver,
)
from app.workflow.artifacts import ArtifactStore


def test_project_context_resolver_uses_project_owned_loader() -> None:
    context = ProjectContext(
        project_id="project-1",
        name="北区项目",
        project_files=[{"file_id": "file-1", "file_hash": "abc"}],
    )
    resolver = ProjectContextResolver(
        loader=lambda project_id, _user, _permissions: (
            context if project_id == "project-1" else None
        )
    )

    resolved = resolver.resolve("project-1", user_id="user-1", permissions=["project:project-1"])
    missing = resolver.resolve("project-missing")

    assert resolved.status == "resolved"
    assert resolved.context is context
    assert missing.status == "missing"


def test_data_resolver_preserves_real_result_id_and_waits_for_query() -> None:
    calls: list[dict] = []

    async def handler(params, context):
        calls.append({"params": params, "context": context})
        return {
            "status": "completed",
            "result_id": "result-real-17",
            "query_type": "aggregate",
            "total_returned": 1,
        }

    resolver = DataResolver(handler=handler)
    resolved = asyncio.run(
        resolver.resolve(
            {"message": "统计矿区面积"},
            project_id="project-1",
            user_id="user-1",
            task_id="task-1",
        )
    )
    waiting = asyncio.run(
        resolver.resolve(
            {},
            project_id="project-1",
            user_id="user-1",
            task_id="task-2",
        )
    )

    assert resolved.status == "resolved"
    assert resolved.source_ref is not None
    assert resolved.source_ref.source_id == "result-real-17"
    assert calls[0]["context"].task_id == "task-1"
    assert waiting.status == "waiting_user"


def test_rag_resolver_reuses_actual_citation_ids() -> None:
    async def handler(_params, _context):
        return {
            "query": "边坡稳定性",
            "answer": "依据资料[C-17]。",
            "evidences": [
                {
                    "evidence_id": "E-17",
                    "chunk_id": "chunk-17",
                    "document_id": "doc-17",
                    "content": "边坡稳定性资料",
                    "page_start": 12,
                }
            ],
            "citations": [
                {
                    "citation_id": "C-17",
                    "chunk_id": "chunk-17",
                    "document_id": "doc-17",
                    "document_title": "勘查报告",
                    "page_start": 12,
                    "page_end": 13,
                }
            ],
        }

    resolved = asyncio.run(
        RAGEvidenceResolver(handler=handler).resolve(
            "边坡稳定性",
            project_id="project-1",
            user_id="user-1",
            task_id="task-1",
        )
    )

    assert resolved.status == "resolved"
    assert [item.source_id for item in resolved.source_refs] == ["C-17"]
    assert resolved.source_refs[0].metadata["chunk_id"] == "chunk-17"


def test_rag_resolver_does_not_turn_no_evidence_into_citation() -> None:
    async def handler(_params, _context):
        return {"query": "不存在的内容", "answer": "", "evidences": [], "citations": []}

    resolved = asyncio.run(
        RAGEvidenceResolver(handler=handler).resolve(
            "不存在的内容",
            project_id="project-1",
            user_id="user-1",
            task_id="task-1",
        )
    )

    assert resolved.status == "missing"
    assert resolved.source_refs == []


def test_workflow_artifact_resolver_checks_managed_file_and_provenance(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path)
    stored = store.put_bytes(
        b"real-gis-artifact",
        project_id="project-1",
        workflow_run_id="run-1",
        node_run_id="node-1",
        artifact_type="map",
        file_format="png",
        temporary=False,
    )
    record = {
        "id": stored.ref.id,
        "project_id": "project-1",
        "workflow_run_id": "run-1",
        "node_run_id": "node-1",
        "artifact_type": "map",
        "format": "png",
        "storage_uri": stored.ref.storage_uri,
        "size_bytes": len(b"real-gis-artifact"),
        "checksum": stored.ref.metadata["checksum"],
    }
    resolver = WorkflowArtifactResolver(
        artifact_store=store,
        loader=lambda artifact_id, _project_id: record if artifact_id == stored.ref.id else None,
    )

    resolved = resolver.resolve(stored.ref.id, project_id="project-1", expected_type="map")
    missing = resolver.resolve("artifact-missing", project_id="project-1")

    assert resolved.status == "resolved"
    assert resolved.source_ref is not None
    assert resolved.source_ref.source_id == stored.ref.id
    assert resolved.managed_path == str(store.path_for_external(stored.ref.id))
    assert missing.status == "missing"


def test_existing_file_resolver_requires_project_file_and_validates_hash() -> None:
    content = b"approved-project-file"
    file_id = "file-17"

    class Storage:
        def get(self, requested_id: str) -> bytes:
            if requested_id != file_id:
                raise FileNotFoundError(requested_id)
            return content

    context = ProjectContext(
        project_id="project-1",
        name="北区项目",
        project_files=[
            {
                "file_id": file_id,
                "file_name": "附件.pdf",
                "file_hash": hashlib.sha256(content).hexdigest(),
            }
        ],
    )
    resolver = ExistingFileResolver(storage=Storage())

    resolved = resolver.resolve(file_id, project_context=context)
    traversal = resolver.resolve("../secret", project_context=context)
    foreign = resolver.resolve("file-18", project_context=context)

    assert resolved.status == "resolved"
    assert resolved.content == content
    assert resolved.source_ref is not None
    assert resolved.source_ref.source_id == file_id
    assert traversal.status == "forbidden"
    assert foreign.status == "missing"
