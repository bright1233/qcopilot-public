import { apiGet, apiMode } from '@/api/client'
import { mockKnowledgeBases } from '@/mock/knowledge'
import type { KnowledgeBase } from '@/types'

export interface ApiKnowledgeBase {
  id: string
  name: string
  description: string
  provider?: string
  permission?: string
  maintainer_id?: string | null
  indexing_technique?: string | null
  doc_form?: string | null
  data_source_type?: string | null
  pipeline_id?: string | null
  icon_info?: Record<string, unknown>
  summary_index_setting?: Record<string, unknown>
  built_in_field_enabled?: boolean
  documents: number
  chunks: number
  embedding_model: string
  embedding_provider?: string
  embedding_dimension?: number
  index_version?: string | null
  rerank_provider?: string
  rerank_model?: string
  degraded?: boolean
  degraded_reason?: string | null
  updated_at: string
  created_at?: string | null
  status: string
  storage: string
  retrieval_config?: Record<string, unknown>
  chunk_config?: Record<string, unknown>
  pipeline_config?: Record<string, unknown>
}

interface KnowledgePage {
  items: ApiKnowledgeBase[]
}

const baseStatus = (status: string): KnowledgeBase['status'] => {
  if (status === 'ready' || status === 'published') return '已发布'
  if (status === 'building' || status === 'indexing') return '构建中'
  return '待配置'
}

export const mapKnowledgeBase = (item: ApiKnowledgeBase): KnowledgeBase => ({
  id: item.id,
  name: item.name,
  description: item.description,
  provider: item.provider === 'external' ? 'external' : 'internal',
  permission: item.permission === 'all_project_members' || item.permission === 'partial_members' ? item.permission : 'only_me',
  maintainerId: item.maintainer_id ?? undefined,
  indexingTechnique:
    item.indexing_technique === 'economy' ? 'economy' : item.indexing_technique === 'high_quality' ? 'high_quality' : undefined,
  docForm:
    item.doc_form === 'hierarchical_model' || item.doc_form === 'qa_model'
      ? item.doc_form
      : item.doc_form === 'text_model'
        ? 'text_model'
        : undefined,
  dataSourceType: item.data_source_type ?? undefined,
  iconInfo: item.icon_info ?? {},
  summaryIndexSetting: item.summary_index_setting ?? {},
  builtInFieldEnabled: item.built_in_field_enabled ?? false,
  documents: item.documents,
  chunks: item.chunks,
  embeddingModel: item.embedding_model,
  embeddingProvider: item.embedding_provider,
  embeddingDimension: item.embedding_dimension,
  indexVersion: item.index_version ?? undefined,
  rerankProvider: item.rerank_provider,
  rerankModel: item.rerank_model,
  degraded: item.degraded ?? false,
  degradedReason: item.degraded_reason ?? undefined,
  updatedAt: item.updated_at.replace('T', ' ').slice(0, 19),
  createdAt: item.created_at?.replace('T', ' ').slice(0, 19),
  status: baseStatus(item.status),
  storage: item.storage,
  retrievalConfig: item.retrieval_config ?? {},
  chunkConfig: item.chunk_config ?? {},
  pipelineConfig: item.pipeline_config ?? {},
})

export interface KnowledgeCatalogProvider {
  list(projectId?: string): Promise<KnowledgeBase[]>
  datasets(projectId?: string, search?: string): Promise<KnowledgeBase[]>
}

const mockProvider: KnowledgeCatalogProvider = {
  async list() {
    return [...mockKnowledgeBases]
  },
  async datasets(_projectId, search = '') {
    return [...mockKnowledgeBases].filter((item) => !search || item.name.toLowerCase().includes(search.toLowerCase()))
  },
}

const apiProvider: KnowledgeCatalogProvider = {
  async list(projectId) {
    const page = await apiGet<KnowledgePage>('/knowledge', projectId ? { params: { project_id: projectId } } : undefined)
    return page.items.map(mapKnowledgeBase)
  },
  async datasets(projectId, search = '') {
    const page = await apiGet<KnowledgePage>('/datasets', {
      params: { ...(projectId ? { project_id: projectId } : {}), ...(search ? { search } : {}) },
    })
    return page.items.map(mapKnowledgeBase)
  },
}

/** Knowledge catalog transport is selected once during bootstrap. */
export const knowledgeCatalogProvider: KnowledgeCatalogProvider = apiMode === 'api' ? apiProvider : mockProvider
