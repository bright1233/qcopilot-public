import { dataCatalogProvider } from '@/bootstrap/data-catalog'
import { dataSourceProvider } from '@/bootstrap/data-source'
import type {
  ApiDataSource,
  DataAsset,
  DataAssetInput,
  DataPreview,
  DataSourceConnectionTest,
  DataSourceInput,
  DataSourceSchema,
  DataSourceSchemaRefreshPayload,
  DataSourceSchemaRefreshResult,
  DataSourceUpdateInput,
  DataSummary,
} from '@/types'
export type {
  ApiDataSource,
  DataAssetInput,
  DataPreview,
  DataSourceConnectionTest,
  DataSourceInput,
  DataSourceSchema,
  DataSourceSchemaColumn,
  DataSourceSchemaRefreshPayload,
  DataSourceSchemaRefreshResult,
  DataSourceSchemaTable,
  DataSourceUpdateInput,
} from '@/types'
export async function getDataAssets(projectId?: string): Promise<DataAsset[]> {
  return dataCatalogProvider.list(projectId)
}
export async function getDataSummary(projectId?: string): Promise<DataSummary> {
  return dataCatalogProvider.summary(projectId)
}

export async function createDataAsset(input: DataAssetInput): Promise<DataAsset> {
  return dataCatalogProvider.create(input)
}

export async function updateDataAsset(id: string, input: Partial<DataAssetInput>): Promise<DataAsset> {
  return dataCatalogProvider.update(id, input)
}

export async function deleteDataAsset(id: string): Promise<void> {
  return dataCatalogProvider.remove(id)
}

export async function uploadDataAsset(id: string, file: File): Promise<DataAsset> {
  return dataCatalogProvider.upload(id, file)
}

export async function getDataPreview(id: string): Promise<DataPreview> {
  return dataCatalogProvider.preview(id)
}

export async function getDataSources(projectId?: string): Promise<ApiDataSource[]> {
  return dataSourceProvider.list(projectId)
}

export async function createDataSource(input: DataSourceInput): Promise<ApiDataSource> {
  return dataSourceProvider.create(input)
}

export async function updateDataSource(id: string, input: DataSourceUpdateInput): Promise<ApiDataSource> {
  return dataSourceProvider.update(id, input)
}

export async function deleteDataSource(id: string): Promise<void> {
  return dataSourceProvider.remove(id)
}

export async function testDataSourceConnection(id: string): Promise<DataSourceConnectionTest> {
  return dataSourceProvider.testConnection(id)
}

export async function getDataSourceSchema(id: string): Promise<DataSourceSchema> {
  return dataSourceProvider.schema(id)
}
export async function refreshDataSourceSchema(id: string, payload: DataSourceSchemaRefreshPayload): Promise<DataSourceSchemaRefreshResult> {
  return dataSourceProvider.refreshSchema(id, payload)
}
