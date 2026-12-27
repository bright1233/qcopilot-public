export interface DataAsset {
  id: string
  name: string
  type: '矢量图层' | '栅格图层' | '文件' | '服务'
  source: string
  project: string
  projectId?: string
  crs: string
  updatedAt: string
  owner: string
  status: '已发布' | '已上传' | '审核中' | '运行中' | '已停用'
  tags: string[]
  size: string
  isDemo?: boolean
  seedVersion?: string
  sourceType?: string
  sourceDescription?: string
  degraded?: boolean
  degradedReason?: string
}

export interface DataSummary {
  total: number
  vector: number
  raster: number
  files: number
  services: number
}

export interface DataAssetInput {
  name: string
  type: DataAsset['type']
  source: string
  project_id: string
  crs: string
  tags: string[]
  status?: DataAsset['status']
}

export interface DataPreview {
  available: boolean
  kind: string
  filename?: string | null
  content_type?: string | null
  size_bytes: number
  checksum?: string | null
  columns: string[]
  rows: string[][]
  text?: string | null
  download_url?: string | null
  message?: string | null
}

export interface ApiDataSource {
  id: string
  name: string
  type: string
  status: string
  read_only: boolean
  project_scope: string[]
  connection_ref?: string
  created_at: string
  updated_at: string
}

export interface DataSourceConnectionTest {
  data_source_id: string
  status: 'healthy' | 'unavailable' | 'disabled'
  checked_at: string
  latency_ms?: number | null
  error_code?: string | null
  message: string
}

export interface DataSourceInput {
  name: string
  type: string
  connection_ref: string
  project_scope: string[]
  read_only?: boolean
}

export interface DataSourceUpdateInput {
  name?: string
  type?: string
  connection_ref?: string
  project_scope?: string[]
  read_only?: boolean
}

export interface DataSourceSchemaColumn {
  column: string
  data_type: string
  nullable: boolean
  primary_key: boolean
  comment?: string | null
  unit?: string | null
  queryable: boolean
  sensitive: boolean
  geometry_type?: string | null
  srid?: number | null
  feature_count_estimate?: number | null
}

export interface DataSourceSchemaTable {
  schema: string
  table: string
  project_ids: string[]
  aliases: string[]
  columns: DataSourceSchemaColumn[]
}

export interface DataSourceSchema {
  data_source_id: string
  schema_version: string
  refreshed_at?: string | null
  tables: DataSourceSchemaTable[]
}

export interface DataSourceSchemaRefreshPayload {
  mode?: 'full' | 'incremental' | 'manual'
  schema_name?: string
}

export interface DataSourceSchemaRefreshResult {
  data_source_id: string
  mode: string
  schema_version: string
  table_count: number
  column_count: number
  refreshed_at: string
}
