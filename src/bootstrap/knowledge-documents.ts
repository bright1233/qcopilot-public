import { apiGet, apiMode, apiPost } from '@/api/client'
import { mockKnowledgeBases, mockKnowledgeDocuments, mockPipelineSteps } from '@/mock/knowledge'
import type { KnowledgeDocument, KnowledgePipelineStep } from '@/types'

export const KNOWLEDGE_INGEST_TIMEOUT_MS = 10 * 60 * 1000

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

export interface ApiDocument {
  id: string
  name: string
  type: string
  status: string
  pages: string
  uploaded_at: string
  position?: number
  batch_id?: string | null
  word_count?: number
  token_count?: number
  hit_count?: number
  indexing_status?: string
  display_status?: string | null
  enabled?: boolean
  archived?: boolean
  is_paused?: boolean
  data_source_type?: string
  data_source_info?: Record<string, unknown>
  error?: string | null
  chunk_count?: number
}

interface DocumentPage {
  items: ApiDocument[]
  total: number
  page: number
  page_size: number
}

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

const fileToBase64 = (file: File): Promise<string> =>
  new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('文件读取失败，请重新选择文件后重试'))
    reader.onload = () => {
      const result = typeof reader.result === 'string' ? reader.result : ''
      const separator = result.indexOf(',')
      if (separator < 0) {
        reject(new Error('文件编码失败，请重新选择文件后重试'))
        return
      }
      resolve(result.slice(separator + 1))
    }
    reader.readAsDataURL(file)
  })

const documentStatus = (status: string): KnowledgeDocument['status'] => {
  if (status === 'ready' || status === 'published') return '已索引'
  if (status === 'uploaded' || status === 'queued' || status === 'indexing' || status === 'running' || status === 'waiting_review')
    return '处理中'
  return '解析失败'
}

export const mapDocument = (item: ApiDocument): KnowledgeDocument => ({
  id: item.id,
  name: item.name,
  type: item.type.toUpperCase() as KnowledgeDocument['type'],
  status: documentStatus(item.status),
  pages: item.pages,
  uploadedAt: item.uploaded_at.replace('T', ' ').slice(0, 19),
  position: item.position,
  batchId: item.batch_id ?? undefined,
  wordCount: item.word_count,
  tokenCount: item.token_count,
  hitCount: item.hit_count,
  chunkCount: item.chunk_count,
  indexingStatus: item.indexing_status ?? item.status,
  displayStatus: item.display_status ?? item.status,
  enabled: item.enabled ?? true,
  archived: item.archived ?? false,
  isPaused: item.is_paused ?? false,
  dataSourceType: item.data_source_type ?? 'file',
  metadata: item.data_source_info ?? {},
  error: item.error,
})

const mapPipeline = (runs: ApiPipelineRun[]): KnowledgePipelineStep[] => {
  const latest = runs[0]
  if (!latest) return []
  const stageOrder = ['source', 'parse', 'clean', 'structure', 'chunk', 'metadata', 'embedding', 'index', 'publish']
  const labels: Record<string, string> = {
    source: 'Source',
    parse: '文档解析',
    clean: '文本清洗',
    structure: '结构识别',
    chunk: 'Chunk',
    metadata: '地矿元数据',
    embedding: 'Embedding',
    index: '索引',
    publish: '发布',
  }
  const current = stageOrder.indexOf(latest.current_stage)
  return stageOrder.map((stage, index) => {
    const completed = latest.status === 'completed' || index < current
    const running = (latest.status === 'queued' || latest.status === 'running' || latest.status === 'waiting_review') && index === current
    const count = Number(latest.metrics.chunk_count ?? latest.metrics.document_count ?? 0)
    return {
      id: stage,
      label: labels[stage],
      description: 'Stage5 RAG Pipeline',
      status: completed ? 'completed' : running ? 'running' : 'pending',
      count: count ? String(count) : '—',
      success: completed ? count : 0,
      failure: latest.error && index === current ? 1 : 0,
    }
  })
}

export interface KnowledgeDocumentProvider {
  uploadDocument(
    knowledgeBaseId: string,
    file: File,
    options?: { reviewBeforeIndex?: boolean; asyncIngest?: boolean },
  ): Promise<KnowledgeIngestionResult | null>
  uploadUrl(
    knowledgeBaseId: string,
    url: string,
    title?: string,
    options?: { reviewBeforeIndex?: boolean; asyncIngest?: boolean },
  ): Promise<KnowledgeIngestionResult | null>
  build(
    knowledgeBaseId: string,
    options?: { reviewBeforeIndex?: boolean; asyncIngest?: boolean },
  ): Promise<{
    status: string
    results?: KnowledgeIngestionResult[]
  } | null>
  list(knowledgeBaseId?: string): Promise<KnowledgeDocument[]>
  pipeline(knowledgeBaseId?: string): Promise<KnowledgePipelineStep[]>
}

const mockProvider: KnowledgeDocumentProvider = {
  async uploadDocument(knowledgeBaseId, file, options = {}) {
    const extension = file.name.split('.').pop()?.toUpperCase()
    const documentId = `doc-${Date.now()}`
    mockKnowledgeDocuments.push({
      id: documentId,
      name: file.name,
      type: extension === 'DOCX' || extension === 'XLSX' ? extension : 'PDF',
      status: '处理中',
      pages: '—',
      uploadedAt: '刚刚',
      chunkCount: 0,
      tokenCount: 0,
      hitCount: 0,
      indexingStatus: 'uploaded',
      displayStatus: 'uploaded',
      enabled: true,
      archived: false,
      isPaused: false,
    })
    const base = mockKnowledgeBases.find((item) => item.id === knowledgeBaseId)
    if (base) base.documents += 1
    return {
      document_id: documentId,
      knowledge_base_id: knowledgeBaseId,
      status: options.reviewBeforeIndex ? 'waiting_review' : 'ready',
    }
  },
  async uploadUrl(knowledgeBaseId, _url, title, options = {}) {
    await this.uploadDocument(
      knowledgeBaseId,
      new File(['网页数据源'], `${title?.trim() || 'web-document'}.html`, { type: 'text/html' }),
      options,
    )
    return null
  },
  async build() {
    return null
  },
  async list() {
    return [...mockKnowledgeDocuments]
  },
  async pipeline() {
    return [...mockPipelineSteps]
  },
}

const apiProvider: KnowledgeDocumentProvider = {
  async uploadDocument(knowledgeBaseId, file, options = {}) {
    const query = options.asyncIngest ? '?async=true' : ''
    return apiPost<
      KnowledgeIngestionResult,
      { file_name: string; mime_type?: string; content_base64: string; review_before_index: boolean }
    >(
      `/knowledge/${knowledgeBaseId}/documents${query}`,
      {
        file_name: file.name,
        mime_type: file.type || undefined,
        content_base64: await fileToBase64(file),
        review_before_index: options.reviewBeforeIndex ?? false,
      },
      { timeout: KNOWLEDGE_INGEST_TIMEOUT_MS },
    )
  },
  async uploadUrl(knowledgeBaseId, url, title, options = {}) {
    const body: { url: string; title?: string; review_before_index?: boolean } = {
      url,
      title: title?.trim() || undefined,
    }
    if (options.reviewBeforeIndex !== undefined) body.review_before_index = options.reviewBeforeIndex
    const query = options.asyncIngest ? '?async=true' : ''
    return apiPost<KnowledgeIngestionResult, typeof body>(`/datasets/${knowledgeBaseId}/documents/url${query}`, body, {
      timeout: KNOWLEDGE_INGEST_TIMEOUT_MS,
    })
  },
  async build(knowledgeBaseId, options = {}) {
    const query = options.asyncIngest ? '?async=true' : ''
    return apiPost<{ status: string; results?: KnowledgeIngestionResult[] }, Record<string, unknown>>(
      `/knowledge/${knowledgeBaseId}/build${query}`,
      {
        document_ids: [],
        duplicate_policy: 'skip',
        review_before_index: options.reviewBeforeIndex ?? false,
      },
    )
  },
  async list(knowledgeBaseId) {
    if (!knowledgeBaseId) return []
    const page = await apiGet<DocumentPage>(`/knowledge/${knowledgeBaseId}/documents`)
    return page.items.map(mapDocument)
  },
  async pipeline(knowledgeBaseId) {
    if (!knowledgeBaseId) return []
    const page = await apiGet<PipelinePage>(`/knowledge/${knowledgeBaseId}/pipeline-runs`)
    return mapPipeline(page.items)
  },
}

/** Document ingestion and pipeline summary transport is selected once during bootstrap. */
export const knowledgeDocumentProvider: KnowledgeDocumentProvider = apiMode === 'api' ? apiProvider : mockProvider
