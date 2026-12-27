from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from app.api.v1.knowledge import _engine
from app.db.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDatasetMember,
    KnowledgeDocument,
    KnowledgeDocumentMetadata,
    KnowledgeMetadataField,
    KnowledgeTag,
    KnowledgeTagBinding,
    KnowledgeVersion,
)
from app.main import app


def test_dify_dataset_contract_covers_document_segments_and_governance() -> None:
    client = TestClient(app)
    base_response = client.post(
        "/api/v1/datasets",
        json={
            "name": "Dify parity contract",
            "project_id": "project_dify_parity_contract",
            "permission": "all_project_members",
            "indexing_technique": "high_quality",
            "doc_form": "text_model",
        },
    )
    assert base_response.status_code == 200
    knowledge_base_id = base_response.json()["data"]["id"]
    document_id = f"doc-dify-parity-{knowledge_base_id}"
    now = datetime.now(UTC)
    session_factory = sessionmaker(bind=_engine(), autoflush=False, autocommit=False)
    try:
        with session_factory() as session:
            session.add(
                KnowledgeDocument(
                    id=document_id,
                    knowledge_base_id=knowledge_base_id,
                    project_id="project_dify_parity_contract",
                    file_id=f"file-{document_id}",
                    file_name="parity.md",
                    file_type="md",
                    mime_type="text/markdown",
                    file_size=32,
                    file_hash=document_id,
                    title="Parity document",
                    status="ready",
                    display_status="ready",
                    created_at=now,
                    updated_at=now,
                )
            )
            session.commit()

        assert client.get(f"/api/v1/datasets/{knowledge_base_id}/documents").status_code == 200
        patched_document = client.patch(
            f"/api/v1/datasets/{knowledge_base_id}/documents/{document_id}",
            json={"name": "renamed.md", "is_paused": True},
        )
        assert patched_document.status_code == 200
        assert patched_document.json()["data"]["name"] == "renamed.md"
        assert patched_document.json()["data"]["display_status"] == "paused"

        segment = client.post(
            f"/api/v1/datasets/{knowledge_base_id}/documents/{document_id}/segments",
            json={"content": "NE 向断裂控制金矿化。", "keywords": ["断裂", "金矿化"]},
        )
        assert segment.status_code == 200
        segment_id = segment.json()["data"]["id"]
        assert client.get(
            f"/api/v1/datasets/{knowledge_base_id}/documents/{document_id}/segments"
        ).json()["data"]["total"] == 1
        updated_segment = client.patch(
            f"/api/v1/datasets/{knowledge_base_id}/documents/{document_id}/segments/{segment_id}",
            json={"content": "NE 向断裂控制金矿化，Au 品位升高。"},
        )
        assert updated_segment.status_code == 200
        assert "Au" in updated_segment.json()["data"]["content"]

        metadata = client.post(
            f"/api/v1/datasets/{knowledge_base_id}/metadata",
            json={"name": "source_type", "field_type": "string"},
        )
        assert metadata.status_code == 200
        metadata_value = client.patch(
            f"/api/v1/datasets/{knowledge_base_id}/documents/{document_id}/metadata",
            json={"values": {"source_type": "field-survey"}},
        )
        assert metadata_value.status_code == 200
        assert metadata_value.json()["data"]["values"]["source_type"] == "field-survey"

        tag = client.post(
            f"/api/v1/datasets/{knowledge_base_id}/tags",
            json={"name": "地质"},
        )
        assert tag.status_code == 200
        member = client.post(
            f"/api/v1/datasets/{knowledge_base_id}/members",
            json={"user_id": "user-parity", "role": "viewer"},
        )
        assert member.status_code == 200
        assert (
            client.get(f"/api/v1/datasets/{knowledge_base_id}/members").json()["data"]["total"]
            == 1
        )

        deleted = client.delete(
            f"/api/v1/datasets/{knowledge_base_id}/documents/{document_id}"
        )
        assert deleted.status_code == 200
        status = client.get(
            f"/api/v1/datasets/{knowledge_base_id}/documents/{document_id}/indexing-status"
        )
        assert status.status_code == 200
        assert status.json()["data"]["status"] == "disabled"
    finally:
        with _engine().begin() as connection:
            for model in (
                KnowledgeTagBinding,
                KnowledgeDocumentMetadata,
                KnowledgeMetadataField,
                KnowledgeDatasetMember,
                KnowledgeChunk,
                KnowledgeDocument,
                KnowledgeVersion,
                KnowledgeTag,
                KnowledgeBase,
            ):
                condition = (
                    model.id == knowledge_base_id
                    if model is KnowledgeBase
                    else (
                        KnowledgeTagBinding.knowledge_base_id == knowledge_base_id
                    )
                    | KnowledgeTagBinding.tag_id.in_(
                        select(KnowledgeTag.id).where(
                            KnowledgeTag.project_id == "project_dify_parity_contract"
                        )
                    )
                    if model is KnowledgeTagBinding
                    else model.knowledge_base_id == knowledge_base_id
                    if hasattr(model, "knowledge_base_id")
                    else model.project_id == "project_dify_parity_contract"
                )
                connection.execute(delete(model.__table__).where(condition))
