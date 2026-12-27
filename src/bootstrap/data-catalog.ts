import { apiDelete, apiGet, apiMode, apiPatch, apiPost, apiUpload } from '@/api/client'
import { mockDataAssets, mockDataSummary } from '@/mock/data'
import type { DataAsset, DataAssetInput, DataPreview, DataSummary } from '@/types'

interface ApiDataAsset {
  id: string
  name: string
  type: string
  source: string
  project: string
  project_id?: string
  crs: string
  updated_at: string
  owner: string
  status: string
  tags: string[]
  size: string
  is_demo?: boolean
  seed_version?: string | null
  source_type?: string | null
  source_description?: string | null
  degraded?: boolean
  degraded_reason?: string | null
}

interface DataPage {
  items: ApiDataAsset[]
}

const typeMap: Record<string, DataAsset['type']> = { vector: '矢量图层', raster: '栅格图层', file: '文件', service: '服务' }
const statusMap: Record<string, DataAsset['status']> = {
  published: '已发布',
  uploaded: '已上传',
  reviewing: '审核中',
  running: '运行中',
  disabled: '已停用',
}

const mapAsset = (item: ApiDataAsset): DataAsset => ({
  id: item.id,
  name: item.name,
  type: typeMap[item.type] ?? (item.type as DataAsset['type']),
  source: item.source,
  project: item.project,
  projectId: item.project_id,
  crs: item.crs,
  updatedAt: item.updated_at.replace('T', ' ').slice(0, 16),
  owner: item.owner,
  status: statusMap[item.status] ?? (item.status as DataAsset['status']),
  tags: item.tags,
  size: item.size,
  isDemo: item.is_demo ?? false,
  seedVersion: item.seed_version ?? undefined,
  sourceType: item.source_type ?? undefined,
  sourceDescription: item.source_description ?? undefined,
  degraded: item.degraded ?? false,
  degradedReason: item.degraded_reason ?? undefined,
})

export interface DataCatalogProvider {
  list(projectId?: string): Promise<DataAsset[]>
  summary(projectId?: string): Promise<DataSummary>
  create(input: DataAssetInput): Promise<DataAsset>
  update(id: string, input: Partial<DataAssetInput>): Promise<DataAsset>
  remove(id: string): Promise<void>
  upload(id: string, file: File): Promise<DataAsset>
  preview(id: string): Promise<DataPreview>
}

const reverseTypeMap: Record<DataAsset['type'], string> = { 矢量图层: 'vector', 栅格图层: 'raster', 文件: 'file', 服务: 'service' }
const reverseStatusMap: Record<DataAsset['status'], string> = {
  已发布: 'published',
  已上传: 'uploaded',
  审核中: 'reviewing',
  运行中: 'running',
  已停用: 'disabled',
}

const mockProvider: DataCatalogProvider = {
  async list(projectId) {
    return projectId ? mockDataAssets.filter((item) => item.projectId === projectId) : [...mockDataAssets]
  },
  async summary(projectId) {
    if (!projectId) return { ...mockDataSummary }
    const assets = mockDataAssets.filter((item) => item.projectId === projectId)
    return {
      total: assets.length,
      vector: assets.filter((item) => item.type === '矢量图层').length,
      raster: assets.filter((item) => item.type === '栅格图层').length,
      files: assets.filter((item) => item.type === '文件').length,
      services: assets.filter((item) => item.type === '服务').length,
    }
  },
  async create(input) {
    const created: DataAsset = {
      ...input,
      id: `data-${Date.now()}`,
      project: '当前项目',
      projectId: input.project_id,
      owner: 'admin',
      updatedAt: '刚刚',
      size: '—',
      status: input.status ?? '审核中',
    }
    mockDataAssets.push(created)
    return created
  },
  async update(id, input) {
    const index = mockDataAssets.findIndex((item) => item.id === id)
    if (index < 0) throw new Error('数据资产不存在')
    const { project_id: projectId, ...changes } = input
    const updated = { ...mockDataAssets[index], ...changes, ...(projectId ? { projectId } : {}), updatedAt: '刚刚' }
    mockDataAssets[index] = updated
    return updated
  },
  async remove() {
    return
  },
  async upload() {
    throw new Error('数据文件上传需要 API 模式')
  },
  async preview() {
    return { available: false, kind: 'unavailable', columns: [], rows: [], size_bytes: 0, message: '当前为演示模式，未连接真实文件。' }
  },
}

const apiProvider: DataCatalogProvider = {
  async list(projectId) {
    const page = await apiGet<DataPage>('/data', projectId ? { params: { project_id: projectId } } : undefined)
    return page.items.map(mapAsset)
  },
  async summary(projectId) {
    return apiGet<DataSummary>('/data/summary', projectId ? { params: { project_id: projectId } } : undefined)
  },
  async create(input) {
    const item = await apiPost<ApiDataAsset, Record<string, unknown>>('/data', {
      ...input,
      type: reverseTypeMap[input.type],
      status: input.status ? reverseStatusMap[input.status] : undefined,
    })
    return mapAsset(item)
  },
  async update(id, input) {
    const body = {
      ...input,
      type: input.type ? reverseTypeMap[input.type] : undefined,
      status: input.status ? reverseStatusMap[input.status] : undefined,
    }
    return mapAsset(await apiPatch<ApiDataAsset, Record<string, unknown>>(`/data/${id}`, body))
  },
  async remove(id) {
    await apiDelete<{ id: string; deleted: boolean }>(`/data/${id}`)
  },
  async upload(id, file) {
    return mapAsset(await apiUpload<ApiDataAsset>(`/data/${id}/upload`, file))
  },
  async preview(id) {
    return apiGet<DataPreview>(`/data/${id}/preview`)
  },
}

export const dataCatalogProvider: DataCatalogProvider = apiMode === 'api' ? apiProvider : mockProvider
