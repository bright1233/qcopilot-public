from __future__ import annotations

from typing import Any

from pydantic import AnyHttpUrl, BaseModel, Field


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str = ""
    project_id: str = Field(min_length=1, max_length=64)
    scope_type: str = "project"
    provider: str = "internal"
    permission: str = "only_me"
    indexing_technique: str | None = None
    doc_form: str | None = None
    data_source_type: str | None = None
    icon_info: dict[str, Any] = Field(default_factory=dict)


class KnowledgeBasePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    retrieval_config: dict[str, Any] | None = None
    chunk_config: dict[str, Any] | None = None
    pipeline_config: dict[str, Any] | None = None
    provider: str | None = None
    permission: str | None = None
    maintainer_id: str | None = None
    indexing_technique: str | None = None
    doc_form: str | None = None
    data_source_type: str | None = None
    icon_info: dict[str, Any] | None = None
    summary_index_setting: dict[str, Any] | None = None
    built_in_field_enabled: bool | None = None


class KnowledgeDocumentUpload(BaseModel):
    file_name: str = Field(min_length=1, max_length=512)
    content_base64: str = Field(min_length=1)
    mime_type: str | None = None
    file_id: str | None = None
    title: str | None = None
    # New visual knowledge pipeline can pause after chunking for human review.
    # Keep the legacy default for existing API clients and migration safety.
    review_before_index: bool = False


class KnowledgeDocumentUrlCreate(BaseModel):
    url: AnyHttpUrl
    title: str | None = Field(default=None, max_length=512)
    review_before_index: bool = False


class KnowledgeDocumentPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=512)
    title: str | None = Field(default=None, max_length=512)
    enabled: bool | None = None
    archived: bool | None = None
    is_paused: bool | None = None


class KnowledgeDatasetMemberCreate(BaseModel):
    user_id: str = Field(min_length=1, max_length=64)
    role: str = Field(default="viewer", min_length=1, max_length=32)


class KnowledgeBuildRequest(BaseModel):
    document_ids: list[str] = Field(default_factory=list)
    duplicate_policy: str = "skip"
    review_before_index: bool = False


class KnowledgePublishRequest(BaseModel):
    version: str | None = None


class KnowledgePipelineRunRead(BaseModel):
    id: str
    document_id: str | None
    knowledge_version_id: str | None
    pipeline_version: str
    status: str
    current_stage: str
    progress: float
    task_id: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    started_at: str
    completed_at: str | None = None


class KnowledgePipelineDefinition(BaseModel):
    schema_version: int = 1
    revision: int = Field(default=1, ge=1)
    status: str = "draft"
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)


class KnowledgePipelineDefinitionUpdate(BaseModel):
    definition: KnowledgePipelineDefinition
    expected_revision: int | None = Field(default=None, ge=1)


class KnowledgePipelinePreviewRequest(BaseModel):
    definition: KnowledgePipelineDefinition
    node_id: str | None = None
    sample_text: str = Field(default="NE向断裂控制金矿化，Au 品位为 3.2 g/t。", max_length=20000)


class KnowledgeChunkRead(BaseModel):
    id: str
    document_id: str
    knowledge_version_id: str | None
    parent_chunk_id: str | None
    chunk_type: str
    heading_path: list[str] = Field(default_factory=list)
    page_start: int | None
    page_end: int | None
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    token_count: int
    embedding_status: str
    fts_status: str
    position: int = 1
    answer: str | None = None
    keywords: list[Any] = Field(default_factory=list)
    enabled: bool = True
    hit_count: int = 0


class KnowledgeChunksData(BaseModel):
    items: list[KnowledgeChunkRead]
    total: int
    page: int = 1
    page_size: int = 20


class KnowledgeRetrievalTestRequest(BaseModel):
    query: str = Field(min_length=1)
    knowledge_base_ids: list[str] = Field(default_factory=list)
    metadata_filters: dict[str, Any] = Field(default_factory=dict)
    top_k: int = Field(default=8, ge=1, le=50)
    search_method: str | None = None
    reranking_enable: bool | None = None
    score_threshold_enabled: bool | None = None
    score_threshold: float | None = Field(default=None, ge=0, le=1)


class KnowledgeRetrievalStage(BaseModel):
    name: str
    count: int
    status: str = "completed"


class KnowledgeRetrievalTestResponse(BaseModel):
    query: str
    stages: list[KnowledgeRetrievalStage]
    evidences: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    answer: str = ""
    warnings: list[str] = Field(default_factory=list)
    latency_ms: int


class KnowledgeSegmentCreate(BaseModel):
    content: str = Field(min_length=1)
    answer: str | None = None
    keywords: list[str] = Field(default_factory=list)
    enabled: bool = True
    parent_chunk_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class KnowledgeSegmentPatch(BaseModel):
    content: str | None = Field(default=None, min_length=1)
    answer: str | None = None
    keywords: list[str] | None = None
    enabled: bool | None = None
    metadata: dict[str, Any] | None = None
    heading_path: list[str] | None = None
    expected_revision: int | None = Field(default=None, ge=1)


class KnowledgeSegmentBatchPatch(BaseModel):
    segment_ids: list[str] = Field(min_length=1)
    enabled: bool
    expected_revisions: dict[str, int] = Field(default_factory=dict)


class KnowledgeSegmentSplit(BaseModel):
    segment_id: str = Field(min_length=1)
    contents: list[str] = Field(min_length=2)
    expected_revision: int | None = Field(default=None, ge=1)


class KnowledgeSegmentMerge(BaseModel):
    segment_ids: list[str] = Field(min_length=2)
    content: str | None = None
    expected_revisions: dict[str, int] = Field(default_factory=dict)


class KnowledgeMetadataFieldCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    field_type: str = "string"
    description: str = ""
    built_in: bool = False
    enabled: bool = True


class KnowledgeMetadataFieldPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    field_type: str | None = None
    description: str | None = None
    enabled: bool | None = None


class KnowledgeMetadataValuePatch(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


class KnowledgeTagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class KnowledgeDatasetMemberRead(BaseModel):
    id: str
    knowledge_base_id: str
    user_id: str
    role: str
    created_at: str
    updated_at: str
