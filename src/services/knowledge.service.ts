import { mockKnowledgeBases, mockRetrievalResults } from '@/mock/knowledge'
import { apiDelete, apiGet, apiPatch, apiPost, apiPut, isApiMode } from '@/api/client'
import { knowledgeCatalogProvider, mapKnowledgeBase, type ApiKnowledgeBase } from '@/bootstrap/knowledge-catalog'
import { KNOWLEDGE_INGEST_TIMEOUT_MS, knowledgeDocumentProvider } from '@/bootstrap/knowledge-documents'
import { knowledgeContentProvider } from '@/bootstrap/knowledge-content'
import type { KnowledgeBase, KnowledgeDocument, KnowledgePipelineStep, RetrievalResult } from '@/types'

export { KNOWLEDGE_INGEST_TIMEOUT_MS } from '@/bootstrap/knowledge-documents'

// 同步兼容接口仍可能包含较长的解析阶段；异步入口返回 202 后由 Run API 轮询，
// 两条路径都使用相同的长超时，避免大文件请求被普通 10 秒超时截断。
interface ApiPipelineRun {
  id: string
  document_id?: string | null
  knowledge_version_id?: string | null
  pipeline_version?: string
  status: string
  current_stage: string
  progress: number
  task_id?: string | null
  metrics: Record<string, unknown>
  error?: string | null
  started_at?: string
  completed_at?: string | null
}
interface PipelinePage {
  items: ApiPipelineRun[]
  total: number
  page: number
  page_size: number
}

export interface KnowledgePipelineNode {
  id: string
  type: string
  version: string
  config: Record<string, unknown>
  position: { x: number; y: number }
}

export interface KnowledgePipelineEdge {
  source: string
  source_port: string
  target: string
  target_port: string
}

export interface KnowledgePipelineDefinition {
  schema_version: number
  revision: number
  status: 'draft' | 'validated' | 'running' | 'published'
  nodes: KnowledgePipelineNode[]
  edges: KnowledgePipelineEdge[]
}

export interface KnowledgePipelineNodeType {
  type: string
  label: string
  category: string
  version: string
  inputs: Array<{ name: string; type: string; required?: boolean }>
  outputs: Array<{ name: string; type: string }>
  config_schema: { type: string; required?: string[]; properties: Record<string, Record<string, unknown>> }
}
interface ApiEvidence {
  evidence_id: string
  document_title: string
  content: string
  page_start?: number | null
  page_end?: number | null
  retrieval_scores?: Record<string, number>
  metadata?: Record<string, unknown>
}
interface RetrievalResponse {
  evidences: ApiEvidence[]
  warnings: string[]
  latency_ms: number
  stages: Array<{ name: string; count: number }>
}
export interface KnowledgeIngestionResult {
  document_id: string
  knowledge_base_id: string
  knowledge_version_id?: string | null
  pipeline_run_id?: string | null
  status: string
  task_id?: string | null
  chunk_count?: number
  error?: string | null
  document?: KnowledgeDocument
}
export interface KnowledgeChunkView {
  id: string
  document: string
  text: string
  tokens: number
  status: string
  position?: number
  parentChunkId?: string | null
  answer?: string | null
  keywords?: string[]
  metadata?: Record<string, unknown>
  enabled?: boolean
  hitCount?: number
}

export interface KnowledgeSegment {
  id: string
  document_id: string
  knowledge_base_id: string
  knowledge_version_id?: string | null
  parent_chunk_id?: string | null
  position: number
  chunk_type: string
  content: string
  answer?: string | null
  keywords: string[]
  metadata: Record<string, unknown>
  token_count: number
  embedding_status: string
  fts_status: string
  enabled: boolean
  hit_count: number
  heading_path: string[]
  page_start?: number | null
  page_end?: number | null
}

export interface KnowledgeMetadataField {
  id: string
  knowledge_base_id: string
  name: string
  field_type: string
  description: string
  built_in: boolean
  enabled: boolean
}

export interface KnowledgeTag {
  id: string
  project_id: string
  name: string
}

export interface KnowledgeDatasetMember {
  id: string
  knowledge_base_id: string
  user_id: string
  role: string
  created_at?: string
  updated_at?: string
}

export interface KnowledgeDocumentMetadata {
  document_id: string
  values: Record<string, unknown>
}

export interface RetrievalOptions {
  search_method?: 'hybrid_search' | 'semantic_search' | 'full_text_search'
  reranking_enable?: boolean
  score_threshold_enabled?: boolean
  score_threshold?: number
}

export async function getKnowledgeBases(projectId?: string): Promise<KnowledgeBase[]> {
  return knowledgeCatalogProvider.list(projectId)
}

export async function getDatasetList(projectId?: string, search = ''): Promise<KnowledgeBase[]> {
  return knowledgeCatalogProvider.datasets(projectId, search)
}

export async function createKnowledgeBase(payload: {
  name: string
  description: string
  project_id: string
  provider?: string
  permission?: string
  indexing_technique?: string
  doc_form?: string
  data_source_type?: string
  icon_info?: Record<string, unknown>
}): Promise<KnowledgeBase> {
  if (!isApiMode()) {
    const created: KnowledgeBase = {
      id: `kb-${Date.now()}`,
      name: payload.name,
      description: payload.description,
      provider: 'internal',
      permission: payload.permission === 'all_project_members' || payload.permission === 'partial_members' ? payload.permission : 'only_me',
      indexingTechnique: payload.indexing_technique === 'economy' ? 'economy' : 'high_quality',
      docForm: payload.doc_form === 'hierarchical_model' || payload.doc_form === 'qa_model' ? payload.doc_form : 'text_model',
      dataSourceType: payload.data_source_type,
      documents: 0,
      chunks: 0,
      embeddingModel: 'text-embedding-v4',
      embeddingProvider: 'qwen',
      embeddingDimension: 1024,
      rerankProvider: 'qwen',
      rerankModel: 'qwen3-rerank',
      updatedAt: '刚刚',
      status: '待配置',
      storage: '0 GB',
    }
    mockKnowledgeBases.push(created)
    return created
  }
  return mapKnowledgeBase(await apiPost<ApiKnowledgeBase, typeof payload>('/knowledge', payload))
}

export async function updateKnowledgeBase(
  knowledgeBaseId: string,
  payload: {
    name?: string
    description?: string
    retrieval_config?: Record<string, unknown>
    chunk_config?: Record<string, unknown>
    pipeline_config?: Record<string, unknown>
    provider?: string
    permission?: string
    maintainer_id?: string
    indexing_technique?: string
    doc_form?: string
    data_source_type?: string
    icon_info?: Record<string, unknown>
    summary_index_setting?: Record<string, unknown>
    built_in_field_enabled?: boolean
  },
): Promise<KnowledgeBase> {
  if (!isApiMode()) {
    const existing = mockKnowledgeBases.find((item) => item.id === knowledgeBaseId) as KnowledgeBase
    return {
      ...existing,
      name: payload.name ?? existing.name,
      description: payload.description ?? existing.description,
      provider: payload.provider === 'external' ? 'external' : payload.provider === 'internal' ? 'internal' : existing.provider,
      permission:
        payload.permission === 'all_project_members' || payload.permission === 'partial_members' || payload.permission === 'only_me'
          ? payload.permission
          : existing.permission,
      indexingTechnique:
        payload.indexing_technique === 'economy' || payload.indexing_technique === 'high_quality'
          ? payload.indexing_technique
          : existing.indexingTechnique,
      docForm:
        payload.doc_form === 'hierarchical_model' || payload.doc_form === 'qa_model' || payload.doc_form === 'text_model'
          ? payload.doc_form
          : existing.docForm,
      retrievalConfig: payload.retrieval_config ?? existing.retrievalConfig,
      chunkConfig: payload.chunk_config ?? existing.chunkConfig,
      pipelineConfig: payload.pipeline_config ?? existing.pipelineConfig,
      updatedAt: '刚刚',
    }
  }
  return mapKnowledgeBase(await apiPatch<ApiKnowledgeBase, typeof payload>(`/knowledge/${knowledgeBaseId}`, payload))
}

export async function disableKnowledgeBase(knowledgeBaseId: string): Promise<void> {
  if (isApiMode()) await apiDelete(`/knowledge/${knowledgeBaseId}`)
}

export async function uploadKnowledgeDocument(
  knowledgeBaseId: string,
  file: File,
  options: { reviewBeforeIndex?: boolean; asyncIngest?: boolean } = {},
): Promise<KnowledgeIngestionResult | null> {
  return knowledgeDocumentProvider.uploadDocument(knowledgeBaseId, file, options)
}

export async function uploadKnowledgeUrl(
  knowledgeBaseId: string,
  url: string,
  title?: string,
  options: { reviewBeforeIndex?: boolean; asyncIngest?: boolean } = {},
): Promise<KnowledgeIngestionResult | null> {
  return knowledgeDocumentProvider.uploadUrl(knowledgeBaseId, url, title, options)
}

export async function buildKnowledgeBase(
  knowledgeBaseId: string,
  options: { reviewBeforeIndex?: boolean; asyncIngest?: boolean } = {},
): Promise<{ status: string; results?: KnowledgeIngestionResult[] } | null> {
  return knowledgeDocumentProvider.build(knowledgeBaseId, options)
}

export async function confirmKnowledgeChunkReview(
  knowledgeBaseId: string,
  documentId: string,
  options: { asyncIngest?: boolean } = {},
): Promise<KnowledgeIngestionResult | null> {
  if (!isApiMode()) return null
  return apiPost<KnowledgeIngestionResult, Record<string, never>>(
    `/knowledge/${knowledgeBaseId}/documents/${documentId}/chunks/review/confirm${options.asyncIngest ? '?async=true' : ''}`,
    {},
    { timeout: KNOWLEDGE_INGEST_TIMEOUT_MS },
  )
}

export async function getKnowledgeDocuments(knowledgeBaseId?: string): Promise<KnowledgeDocument[]> {
  return knowledgeDocumentProvider.list(knowledgeBaseId)
}

export async function getKnowledgePipeline(knowledgeBaseId?: string): Promise<KnowledgePipelineStep[]> {
  return knowledgeDocumentProvider.pipeline(knowledgeBaseId)
}

export interface KnowledgePipelineRunDetail {
  id: string
  document_id?: string | null
  knowledge_version_id?: string | null
  pipeline_version?: string
  status: string
  current_stage: string
  progress: number
  task_id?: string | null
  metrics: Record<string, unknown>
  error?: string | null
  started_at?: string
  completed_at?: string | null
}

export async function getKnowledgePipelineRuns(knowledgeBaseId: string): Promise<KnowledgePipelineRunDetail[]> {
  if (!isApiMode()) return []
  const page = await apiGet<PipelinePage>(`/knowledge/${knowledgeBaseId}/pipeline-runs`)
  return page.items
}

export async function waitForKnowledgePipelineRun(
  knowledgeBaseId: string,
  runId: string,
  options: { timeoutMs?: number; pollMs?: number } = {},
): Promise<KnowledgePipelineRunDetail | null> {
  if (!isApiMode()) return null
  const timeoutMs = options.timeoutMs ?? KNOWLEDGE_INGEST_TIMEOUT_MS
  const pollMs = options.pollMs ?? 1500
  const deadline = Date.now() + timeoutMs
  let latest: KnowledgePipelineRunDetail | undefined
  while (Date.now() <= deadline) {
    const runs = await getKnowledgePipelineRuns(knowledgeBaseId)
    latest = runs.find((run) => run.id === runId)
    if (latest && ['waiting_review', 'completed', 'failed', 'cancelled'].includes(latest.status)) return latest
    await new Promise((resolve) => window.setTimeout(resolve, pollMs))
  }
  throw new Error(`Pipeline Run ${latest?.id ?? runId} 在 ${Math.round(timeoutMs / 1000)} 秒内未完成`)
}

export async function cancelKnowledgePipelineRun(
  knowledgeBaseId: string,
  runId: string,
): Promise<{ run_id: string; status: string } | null> {
  if (!isApiMode()) return null
  return apiPost<{ run_id: string; status: string }, Record<string, never>>(
    `/knowledge/${knowledgeBaseId}/pipeline-runs/${runId}/cancel`,
    {},
  )
}

export async function retryKnowledgePipelineRun(knowledgeBaseId: string, runId: string): Promise<KnowledgeIngestionResult | null> {
  if (!isApiMode()) return null
  return apiPost<KnowledgeIngestionResult, Record<string, never>>(`/knowledge/${knowledgeBaseId}/pipeline-runs/${runId}/retry`, {})
}

export async function getKnowledgePipelineDefinition(knowledgeBaseId: string): Promise<KnowledgePipelineDefinition> {
  if (!isApiMode()) {
    return {
      schema_version: 1,
      revision: 1,
      status: 'draft',
      nodes: [],
      edges: [],
    }
  }
  return apiGet<KnowledgePipelineDefinition>(`/knowledge/${knowledgeBaseId}/pipeline-definition`)
}

export async function getKnowledgePipelineNodeTypes(): Promise<KnowledgePipelineNodeType[]> {
  if (!isApiMode()) return []
  return apiGet<KnowledgePipelineNodeType[]>('/knowledge/pipeline-node-types')
}

export async function validateKnowledgePipelineDefinition(
  definition: KnowledgePipelineDefinition,
): Promise<{ valid: boolean; issues: Array<Record<string, unknown>> }> {
  if (!isApiMode()) return { valid: true, issues: [] }
  return apiPost<{ valid: boolean; issues: Array<Record<string, unknown>> }, KnowledgePipelineDefinition>(
    '/knowledge/pipeline-definitions/validate',
    definition,
  )
}

export async function previewKnowledgePipelineDefinition(
  definition: KnowledgePipelineDefinition,
  nodeId?: string | null,
  sampleText?: string,
): Promise<{
  preview_id: string
  node_id: string | null
  node_type: string
  estimated_tokens: number
  estimated_chunks: number
  index_written: boolean
  sample: string
}> {
  if (!isApiMode()) {
    return {
      preview_id: `preview_${Date.now()}`,
      node_id: nodeId ?? null,
      node_type: 'pipeline',
      estimated_tokens: 0,
      estimated_chunks: 0,
      index_written: false,
      sample: sampleText ?? '',
    }
  }
  return apiPost('/knowledge/pipeline-definitions/preview', {
    definition,
    node_id: nodeId ?? null,
    sample_text: sampleText ?? 'NE向断裂控制金矿化，Au 品位为 3.2 g/t。',
  })
}

export async function saveKnowledgePipelineDefinition(
  knowledgeBaseId: string,
  definition: KnowledgePipelineDefinition,
  expectedRevision: number,
): Promise<KnowledgePipelineDefinition> {
  if (!isApiMode()) return { ...definition, revision: expectedRevision + 1 }
  return apiPut<KnowledgePipelineDefinition, { definition: KnowledgePipelineDefinition; expected_revision: number }>(
    `/knowledge/${knowledgeBaseId}/pipeline-definition`,
    { definition, expected_revision: expectedRevision },
  )
}

export async function getKnowledgeChunks(knowledgeBaseId?: string): Promise<KnowledgeChunkView[]> {
  return knowledgeContentProvider.chunks(knowledgeBaseId)
}

export async function getKnowledgeSegments(knowledgeBaseId: string, documentId: string): Promise<KnowledgeSegment[]> {
  return knowledgeContentProvider.segments(knowledgeBaseId, documentId)
}

export async function createKnowledgeSegment(
  knowledgeBaseId: string,
  documentId: string,
  payload: Pick<KnowledgeSegment, 'content'> &
    Partial<Pick<KnowledgeSegment, 'answer' | 'keywords' | 'enabled' | 'parent_chunk_id' | 'metadata'>>,
): Promise<KnowledgeSegment> {
  return knowledgeContentProvider.createSegment(knowledgeBaseId, documentId, payload)
}

export async function updateKnowledgeSegment(
  knowledgeBaseId: string,
  documentId: string,
  segmentId: string,
  payload: Partial<Pick<KnowledgeSegment, 'content' | 'answer' | 'keywords' | 'enabled' | 'metadata' | 'heading_path'>>,
): Promise<KnowledgeSegment> {
  return knowledgeContentProvider.updateSegment(knowledgeBaseId, documentId, segmentId, payload)
}

export async function deleteKnowledgeSegment(knowledgeBaseId: string, documentId: string, segmentId: string): Promise<void> {
  await knowledgeContentProvider.deleteSegment(knowledgeBaseId, documentId, segmentId)
}

export async function updateKnowledgeDocument(
  knowledgeBaseId: string,
  documentId: string,
  payload: { name?: string; title?: string; enabled?: boolean; archived?: boolean; is_paused?: boolean },
): Promise<KnowledgeDocument | null> {
  return knowledgeContentProvider.updateDocument(knowledgeBaseId, documentId, payload)
}

export async function deleteKnowledgeDocument(knowledgeBaseId: string, documentId: string): Promise<void> {
  await knowledgeContentProvider.deleteDocument(knowledgeBaseId, documentId)
}

export async function pauseKnowledgeDocument(knowledgeBaseId: string, documentId: string): Promise<void> {
  await knowledgeContentProvider.pauseDocument(knowledgeBaseId, documentId)
}

export async function resumeKnowledgeDocument(knowledgeBaseId: string, documentId: string): Promise<void> {
  await knowledgeContentProvider.resumeDocument(knowledgeBaseId, documentId)
}

export async function reindexKnowledgeDocument(
  knowledgeBaseId: string,
  documentId: string,
  options: { asyncIngest?: boolean } = {},
): Promise<KnowledgeIngestionResult | null> {
  return knowledgeContentProvider.reindexDocument(knowledgeBaseId, documentId, options)
}

export async function getKnowledgeMetadataFields(knowledgeBaseId: string): Promise<KnowledgeMetadataField[]> {
  return knowledgeContentProvider.metadataFields(knowledgeBaseId)
}

export async function createKnowledgeMetadataField(
  knowledgeBaseId: string,
  payload: Pick<KnowledgeMetadataField, 'name'> &
    Partial<Pick<KnowledgeMetadataField, 'field_type' | 'description' | 'built_in' | 'enabled'>>,
): Promise<KnowledgeMetadataField> {
  return knowledgeContentProvider.createMetadataField(knowledgeBaseId, payload)
}

export async function updateKnowledgeMetadataField(
  knowledgeBaseId: string,
  metadataId: string,
  payload: Partial<Pick<KnowledgeMetadataField, 'name' | 'field_type' | 'description' | 'enabled'>>,
): Promise<KnowledgeMetadataField> {
  return knowledgeContentProvider.updateMetadataField(knowledgeBaseId, metadataId, payload)
}

export async function deleteKnowledgeMetadataField(knowledgeBaseId: string, metadataId: string): Promise<void> {
  await knowledgeContentProvider.deleteMetadataField(knowledgeBaseId, metadataId)
}

export async function updateKnowledgeDocumentMetadata(
  knowledgeBaseId: string,
  documentId: string,
  values: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return knowledgeContentProvider.updateDocumentMetadata(knowledgeBaseId, documentId, values)
}

export async function getKnowledgeDocumentMetadata(knowledgeBaseId: string, documentId: string): Promise<KnowledgeDocumentMetadata> {
  return knowledgeContentProvider.documentMetadata(knowledgeBaseId, documentId)
}

export async function getKnowledgeTags(knowledgeBaseId: string): Promise<KnowledgeTag[]> {
  return knowledgeContentProvider.tags(knowledgeBaseId)
}

export async function getKnowledgeMembers(knowledgeBaseId: string): Promise<KnowledgeDatasetMember[]> {
  return knowledgeContentProvider.members(knowledgeBaseId)
}

export async function addKnowledgeMember(
  knowledgeBaseId: string,
  payload: { user_id: string; role: string },
): Promise<KnowledgeDatasetMember> {
  return knowledgeContentProvider.addMember(knowledgeBaseId, payload)
}

export async function removeKnowledgeMember(knowledgeBaseId: string, userId: string): Promise<void> {
  await knowledgeContentProvider.removeMember(knowledgeBaseId, userId)
}

export async function createKnowledgeTag(knowledgeBaseId: string, name: string): Promise<KnowledgeTag> {
  return knowledgeContentProvider.createTag(knowledgeBaseId, name)
}

export async function testKnowledgeRetrieval(
  query: string,
  knowledgeBaseId?: string,
  topK = 8,
  options: RetrievalOptions = {},
): Promise<RetrievalResult[]> {
  if (!isApiMode()) {
    await new Promise((resolve) => window.setTimeout(resolve, 420))
    return mockRetrievalResults.map((item, index) => ({ ...item, score: Math.max(0.72, item.score - (query.trim() ? index * 0.015 : 0)) }))
  }
  if (!knowledgeBaseId) return []
  const response = await apiPost<RetrievalResponse, { query: string; top_k: number } & RetrievalOptions>(
    `/knowledge/${knowledgeBaseId}/retrieval-test`,
    {
      query,
      top_k: topK,
      ...options,
    },
  )
  return response.evidences.map((item, index) => ({
    id: item.evidence_id,
    title: item.document_title,
    snippet: item.content,
    score: item.retrieval_scores?.rerank_score ?? item.retrieval_scores?.rrf_score ?? Math.max(0.1, 1 - index * 0.1),
    page: item.page_start ? `P.${item.page_start}${item.page_end && item.page_end !== item.page_start ? `-${item.page_end}` : ''}` : '—',
    metadata: Object.fromEntries(
      Object.entries(item.metadata ?? {}).map(([key, value]) => [key, Array.isArray(value) ? value.join(', ') : String(value)]),
    ),
  }))
}
