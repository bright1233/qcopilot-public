import { defineStore } from 'pinia'
import {
  createKnowledgeBase,
  disableKnowledgeBase,
  getKnowledgeBases,
  getKnowledgeChunks,
  getKnowledgeDocuments,
  getKnowledgePipeline,
  updateKnowledgeBase,
  type KnowledgeChunkView,
  type RetrievalOptions,
  testKnowledgeRetrieval,
} from '@/services/knowledge.service'
import type { KnowledgeBase, KnowledgeDocument, KnowledgePipelineStep, RetrievalResult } from '@/types'
export const useKnowledgeStore = defineStore('knowledge', {
  state: () => ({
    bases: [] as KnowledgeBase[],
    documents: [] as KnowledgeDocument[],
    pipeline: [] as KnowledgePipelineStep[],
    chunks: [] as KnowledgeChunkView[],
    retrievalResults: [] as RetrievalResult[],
    retrievalLoading: false,
    loaded: false,
    projectId: null as string | null,
  }),
  actions: {
    async load(projectId?: string): Promise<void> {
      if (this.projectId !== projectId) {
        this.bases = []
        this.documents = []
        this.pipeline = []
        this.chunks = []
        this.retrievalResults = []
        this.loaded = false
      }
      this.projectId = projectId ?? null
      this.bases = await getKnowledgeBases(projectId)
      await this.loadDetails(this.bases[0]?.id)
      this.loaded = true
    },
    async loadDetails(knowledgeBaseId?: string): Promise<void> {
      if (!knowledgeBaseId) {
        this.documents = []
        this.pipeline = []
        this.chunks = []
        return
      }
      this.documents = await getKnowledgeDocuments(knowledgeBaseId)
      this.pipeline = await getKnowledgePipeline(knowledgeBaseId)
      this.chunks = await getKnowledgeChunks(knowledgeBaseId)
    },
    async createBase(name: string, description: string, projectId: string): Promise<void> {
      const base = await createKnowledgeBase({ name, description, project_id: projectId })
      this.bases.push(base)
    },
    async updateBase(
      id: string,
      payload: {
        name?: string
        description?: string
        retrieval_config?: Record<string, unknown>
        chunk_config?: Record<string, unknown>
        pipeline_config?: Record<string, unknown>
      },
    ): Promise<void> {
      const base = await updateKnowledgeBase(id, payload)
      const index = this.bases.findIndex((item) => item.id === id)
      if (index >= 0) this.bases[index] = base
    },
    async disableBase(id: string): Promise<void> {
      await disableKnowledgeBase(id)
      const item = this.bases.find((base) => base.id === id)
      if (item) item.status = '待配置'
    },
    addBase(base: KnowledgeBase): void {
      this.bases.push(base)
    },
    removeBase(id: string): void {
      if (this.bases.length > 1) this.bases = this.bases.filter((item) => item.id !== id)
    },
    async retrieve(query: string, knowledgeBaseId?: string, topK = 8, options: RetrievalOptions = {}): Promise<void> {
      this.retrievalLoading = true
      try {
        this.retrievalResults = await testKnowledgeRetrieval(query, knowledgeBaseId, topK, options)
      } finally {
        this.retrievalLoading = false
      }
    },
  },
})
