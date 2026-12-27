export interface KnowledgeBase {
  id: string
  name: string
  description: string
  provider?: 'internal' | 'external'
  permission?: 'only_me' | 'all_project_members' | 'partial_members'
  maintainerId?: string
  indexingTechnique?: 'high_quality' | 'economy'
  docForm?: 'text_model' | 'hierarchical_model' | 'qa_model'
  dataSourceType?: string
  iconInfo?: Record<string, unknown>
  summaryIndexSetting?: Record<string, unknown>
  builtInFieldEnabled?: boolean
  documents: number
  chunks: number
  embeddingModel: string
  embeddingProvider?: string
  embeddingDimension?: number
  indexVersion?: string
  rerankProvider?: string
  rerankModel?: string
  degraded?: boolean
  degradedReason?: string
  updatedAt: string
  status: '已发布' | '构建中' | '待配置'
  storage: string
  createdAt?: string
  retrievalConfig?: Record<string, unknown>
  chunkConfig?: Record<string, unknown>
  pipelineConfig?: Record<string, unknown>
}

export interface KnowledgeDocument {
  id: string
  name: string
  type: 'PDF' | 'DOCX' | 'XLSX'
  status: '已索引' | '处理中' | '解析失败'
  pages: string
  uploadedAt: string
  position?: number
  batchId?: string
  wordCount?: number
  tokenCount?: number
  hitCount?: number
  chunkCount?: number
  indexingStatus?: string
  displayStatus?: string
  enabled?: boolean
  archived?: boolean
  isPaused?: boolean
  dataSourceType?: string
  metadata?: Record<string, unknown>
  error?: string | null
}

export interface KnowledgePipelineStep {
  id: string
  label: string
  description: string
  status: 'completed' | 'running' | 'pending' | 'failed'
  count: string
  success: number
  failure: number
}

export interface RetrievalResult {
  id: string
  title: string
  snippet: string
  score: number
  page: string
  metadata: Record<string, string>
}
