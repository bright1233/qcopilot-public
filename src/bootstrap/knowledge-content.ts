import { apiDelete, apiGet, apiMode, apiPatch, apiPost } from '@/api/client'
import { mapDocument, type ApiDocument, type KnowledgeIngestionResult } from '@/bootstrap/knowledge-documents'
import type { KnowledgeDocument } from '@/types'
import type {
  KnowledgeChunkView,
  KnowledgeDatasetMember,
  KnowledgeDocumentMetadata,
  KnowledgeMetadataField,
  KnowledgeSegment,
  KnowledgeTag,
} from '@/services/knowledge.service'

export interface KnowledgeContentProvider {
  chunks(knowledgeBaseId?: string): Promise<KnowledgeChunkView[]>
  segments(knowledgeBaseId: string, documentId: string): Promise<KnowledgeSegment[]>
  createSegment(
    knowledgeBaseId: string,
    documentId: string,
    payload: Pick<KnowledgeSegment, 'content'> &
      Partial<Pick<KnowledgeSegment, 'answer' | 'keywords' | 'enabled' | 'parent_chunk_id' | 'metadata'>>,
  ): Promise<KnowledgeSegment>
  updateSegment(
    knowledgeBaseId: string,
    documentId: string,
    segmentId: string,
    payload: Partial<Pick<KnowledgeSegment, 'content' | 'answer' | 'keywords' | 'enabled' | 'metadata' | 'heading_path'>>,
  ): Promise<KnowledgeSegment>
  deleteSegment(knowledgeBaseId: string, documentId: string, segmentId: string): Promise<void>
  updateDocument(
    knowledgeBaseId: string,
    documentId: string,
    payload: { name?: string; title?: string; enabled?: boolean; archived?: boolean; is_paused?: boolean },
  ): Promise<KnowledgeDocument | null>
  deleteDocument(knowledgeBaseId: string, documentId: string): Promise<void>
  pauseDocument(knowledgeBaseId: string, documentId: string): Promise<void>
  resumeDocument(knowledgeBaseId: string, documentId: string): Promise<void>
  reindexDocument(
    knowledgeBaseId: string,
    documentId: string,
    options?: { asyncIngest?: boolean },
  ): Promise<KnowledgeIngestionResult | null>
  metadataFields(knowledgeBaseId: string): Promise<KnowledgeMetadataField[]>
  createMetadataField(
    knowledgeBaseId: string,
    payload: Pick<KnowledgeMetadataField, 'name'> &
      Partial<Pick<KnowledgeMetadataField, 'field_type' | 'description' | 'built_in' | 'enabled'>>,
  ): Promise<KnowledgeMetadataField>
  updateMetadataField(
    knowledgeBaseId: string,
    metadataId: string,
    payload: Partial<Pick<KnowledgeMetadataField, 'name' | 'field_type' | 'description' | 'enabled'>>,
  ): Promise<KnowledgeMetadataField>
  deleteMetadataField(knowledgeBaseId: string, metadataId: string): Promise<void>
  updateDocumentMetadata(knowledgeBaseId: string, documentId: string, values: Record<string, unknown>): Promise<Record<string, unknown>>
  documentMetadata(knowledgeBaseId: string, documentId: string): Promise<KnowledgeDocumentMetadata>
  tags(knowledgeBaseId: string): Promise<KnowledgeTag[]>
  members(knowledgeBaseId: string): Promise<KnowledgeDatasetMember[]>
  addMember(knowledgeBaseId: string, payload: { user_id: string; role: string }): Promise<KnowledgeDatasetMember>
  removeMember(knowledgeBaseId: string, userId: string): Promise<void>
  createTag(knowledgeBaseId: string, name: string): Promise<KnowledgeTag>
}

interface ApiChunk {
  id: string
  document_id: string
  content: string
  token_count: number
  embedding_status: string
  parent_chunk_id?: string | null
  position?: number
  answer?: string | null
  keywords?: string[]
  metadata?: Record<string, unknown>
  enabled?: boolean
  hit_count?: number
}

const mapChunk = (item: ApiChunk): KnowledgeChunkView => ({
  id: item.id,
  document: item.document_id,
  text: item.content,
  tokens: item.token_count,
  status: item.embedding_status === 'ready' ? '已向量化' : '待处理',
  position: item.position,
  parentChunkId: item.parent_chunk_id,
  answer: item.answer,
  keywords: item.keywords,
  metadata: item.metadata,
  enabled: item.enabled,
  hitCount: item.hit_count,
})

const mockSegment = (
  knowledgeBaseId: string,
  documentId: string,
  id: string,
  payload: Partial<Pick<KnowledgeSegment, 'content' | 'answer' | 'keywords' | 'enabled' | 'metadata'>>,
): KnowledgeSegment => ({
  id,
  document_id: documentId,
  knowledge_base_id: knowledgeBaseId,
  position: 1,
  chunk_type: 'text_chunk',
  content: payload.content ?? '',
  answer: payload.answer ?? null,
  keywords: payload.keywords ?? [],
  metadata: payload.metadata ?? {},
  token_count: Math.max(1, Math.ceil((payload.content ?? '').length / 4)),
  embedding_status: 'pending',
  fts_status: 'pending',
  enabled: payload.enabled ?? true,
  hit_count: 0,
  heading_path: [],
})

const mockProvider: KnowledgeContentProvider = {
  async chunks() {
    return []
  },
  async segments() {
    return []
  },
  async createSegment(knowledgeBaseId, documentId, payload) {
    return mockSegment(knowledgeBaseId, documentId, `seg-${Date.now()}`, payload)
  },
  async updateSegment(knowledgeBaseId, documentId, segmentId, payload) {
    return mockSegment(knowledgeBaseId, documentId, segmentId, payload)
  },
  async deleteSegment() {},
  async updateDocument() {
    return null
  },
  async deleteDocument() {},
  async pauseDocument() {},
  async resumeDocument() {},
  async reindexDocument() {
    return null
  },
  async metadataFields() {
    return []
  },
  async createMetadataField(knowledgeBaseId, payload) {
    return {
      id: `meta-${Date.now()}`,
      knowledge_base_id: knowledgeBaseId,
      name: payload.name,
      field_type: payload.field_type ?? 'string',
      description: payload.description ?? '',
      built_in: payload.built_in ?? false,
      enabled: payload.enabled ?? true,
    }
  },
  async updateMetadataField(knowledgeBaseId, metadataId, payload) {
    return {
      id: metadataId,
      knowledge_base_id: knowledgeBaseId,
      name: payload.name ?? '',
      field_type: payload.field_type ?? 'string',
      description: payload.description ?? '',
      built_in: false,
      enabled: payload.enabled ?? true,
    }
  },
  async deleteMetadataField() {},
  async updateDocumentMetadata(_knowledgeBaseId, _documentId, values) {
    return values
  },
  async documentMetadata(_knowledgeBaseId, documentId) {
    return { document_id: documentId, values: {} }
  },
  async tags() {
    return []
  },
  async members() {
    return []
  },
  async addMember(knowledgeBaseId, payload) {
    return { id: `member-${Date.now()}`, knowledge_base_id: knowledgeBaseId, ...payload }
  },
  async removeMember() {},
  async createTag(_knowledgeBaseId, name) {
    return { id: `tag-${Date.now()}`, project_id: '', name }
  },
}

const apiProvider: KnowledgeContentProvider = {
  async chunks(knowledgeBaseId) {
    if (!knowledgeBaseId) return []
    const page = await apiGet<{ items: ApiChunk[]; total: number; page: number; page_size: number }>(`/knowledge/${knowledgeBaseId}/chunks`)
    return page.items.map(mapChunk)
  },
  async segments(knowledgeBaseId, documentId) {
    const items: KnowledgeSegment[] = []
    let page = 1
    let total: number
    do {
      const response = await apiGet<{ items: KnowledgeSegment[]; total: number }>(
        `/datasets/${knowledgeBaseId}/documents/${documentId}/segments`,
        { params: { page, page_size: 100 } },
      )
      items.push(...response.items)
      total = response.total
      page += 1
    } while (items.length < total && page <= 100)
    return items
  },
  createSegment: (knowledgeBaseId, documentId, payload) =>
    apiPost(`/datasets/${knowledgeBaseId}/documents/${documentId}/segments`, payload),
  updateSegment: (knowledgeBaseId, documentId, segmentId, payload) =>
    apiPatch(`/datasets/${knowledgeBaseId}/documents/${documentId}/segments/${segmentId}`, payload),
  async deleteSegment(knowledgeBaseId, documentId, segmentId) {
    await apiDelete(`/datasets/${knowledgeBaseId}/documents/${documentId}/segments/${segmentId}`)
  },
  async updateDocument(knowledgeBaseId, documentId, payload) {
    const document = await apiPatch<ApiDocument, typeof payload>(`/datasets/${knowledgeBaseId}/documents/${documentId}`, payload)
    return mapDocument(document)
  },
  async deleteDocument(knowledgeBaseId, documentId) {
    await apiDelete(`/datasets/${knowledgeBaseId}/documents/${documentId}`)
  },
  async pauseDocument(knowledgeBaseId, documentId) {
    await apiPost(`/datasets/${knowledgeBaseId}/documents/${documentId}/pause`, {})
  },
  async resumeDocument(knowledgeBaseId, documentId) {
    await apiPost(`/datasets/${knowledgeBaseId}/documents/${documentId}/resume`, {})
  },
  reindexDocument: (knowledgeBaseId, documentId, options = {}) =>
    apiPost(`/datasets/${knowledgeBaseId}/documents/${documentId}/reindex${options.asyncIngest ? '?async=true' : ''}`, {}),
  async metadataFields(knowledgeBaseId) {
    const response = await apiGet<{ items: KnowledgeMetadataField[] }>(`/datasets/${knowledgeBaseId}/metadata`)
    return response.items
  },
  createMetadataField: (knowledgeBaseId, payload) => apiPost(`/datasets/${knowledgeBaseId}/metadata`, payload),
  updateMetadataField: (knowledgeBaseId, metadataId, payload) => apiPatch(`/datasets/${knowledgeBaseId}/metadata/${metadataId}`, payload),
  async deleteMetadataField(knowledgeBaseId, metadataId) {
    await apiDelete(`/datasets/${knowledgeBaseId}/metadata/${metadataId}`)
  },
  async updateDocumentMetadata(knowledgeBaseId, documentId, values) {
    const response = await apiPatch<{ document_id: string; values: Record<string, unknown> }, { values: Record<string, unknown> }>(
      `/datasets/${knowledgeBaseId}/documents/${documentId}/metadata`,
      { values },
    )
    return response.values
  },
  documentMetadata: (knowledgeBaseId, documentId) => apiGet(`/datasets/${knowledgeBaseId}/documents/${documentId}/metadata`),
  async tags(knowledgeBaseId) {
    const response = await apiGet<{ items: KnowledgeTag[] }>(`/datasets/${knowledgeBaseId}/tags`)
    return response.items
  },
  async members(knowledgeBaseId) {
    const response = await apiGet<{ items: KnowledgeDatasetMember[] }>(`/datasets/${knowledgeBaseId}/members`)
    return response.items
  },
  addMember: (knowledgeBaseId, payload) => apiPost(`/datasets/${knowledgeBaseId}/members`, payload),
  async removeMember(knowledgeBaseId, userId) {
    await apiDelete(`/datasets/${knowledgeBaseId}/members/${encodeURIComponent(userId)}`)
  },
  createTag: (knowledgeBaseId, name) => apiPost(`/datasets/${knowledgeBaseId}/tags`, { name }),
}

/** Knowledge document content and metadata transport is selected once during bootstrap. */
export const knowledgeContentProvider: KnowledgeContentProvider = apiMode === 'api' ? apiProvider : mockProvider
