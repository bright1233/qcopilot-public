import { apiDelete, apiGet, apiMode, apiPatch, apiPost } from '@/api/client'
import type {
  ApiDataSource,
  DataSourceConnectionTest,
  DataSourceInput,
  DataSourceSchema,
  DataSourceSchemaRefreshPayload,
  DataSourceSchemaRefreshResult,
  DataSourceUpdateInput,
} from '@/types'

export interface DataSourceProvider {
  list(projectId?: string): Promise<ApiDataSource[]>
  create(input: DataSourceInput): Promise<ApiDataSource>
  update(id: string, input: DataSourceUpdateInput): Promise<ApiDataSource>
  remove(id: string): Promise<void>
  testConnection(id: string): Promise<DataSourceConnectionTest>
  schema(id: string): Promise<DataSourceSchema>
  refreshSchema(id: string, payload: DataSourceSchemaRefreshPayload): Promise<DataSourceSchemaRefreshResult>
}

const mockOnlyError = (message: string): Promise<never> => Promise.reject(new Error(message))

const mockProvider: DataSourceProvider = {
  list: async () => [],
  create: () => mockOnlyError('数据源写入需要 API 模式'),
  update: () => mockOnlyError('数据源修改需要 API 模式'),
  remove: () => mockOnlyError('数据源删除需要 API 模式'),
  testConnection: () => mockOnlyError('数据源连接测试需要 API 模式'),
  schema: () => mockOnlyError('数据源 Schema 需要 API 模式'),
  refreshSchema: () => mockOnlyError('数据源 Schema 刷新需要 API 模式'),
}

const apiProvider: DataSourceProvider = {
  async list(projectId) {
    return apiGet<ApiDataSource[]>('/data-sources', projectId ? { params: { project_id: projectId } } : undefined)
  },
  async create(input) {
    return apiPost<ApiDataSource, DataSourceInput>('/data-sources', { ...input, read_only: input.read_only ?? true })
  },
  async update(id, input) {
    return apiPatch<ApiDataSource, DataSourceUpdateInput>(`/data-sources/${encodeURIComponent(id)}`, input)
  },
  async remove(id) {
    await apiDelete<{ id: string; deleted: boolean }>(`/data-sources/${encodeURIComponent(id)}`)
  },
  async testConnection(id) {
    return apiPost<DataSourceConnectionTest, Record<string, never>>(`/data-sources/${encodeURIComponent(id)}/connection-test`, {})
  },
  async schema(id) {
    return apiGet<DataSourceSchema>(`/data-sources/${encodeURIComponent(id)}/schema`)
  },
  async refreshSchema(id, payload) {
    return apiPost<DataSourceSchemaRefreshResult, DataSourceSchemaRefreshPayload>(
      `/data-sources/${encodeURIComponent(id)}/schema/refresh`,
      { mode: payload.mode ?? 'full', schema_name: payload.schema_name },
    )
  },
}

/** Data-source and schema transport is selected once during bootstrap. */
export const dataSourceProvider: DataSourceProvider = apiMode === 'api' ? apiProvider : mockProvider
