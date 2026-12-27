import { apiGet, apiPost, isApiMode } from '@/api/client'

export interface Algorithm {
  id: string
  name: string
  label: string
  description: string
  category: string
  runtime_tool_name?: string | null
  provider?: string
  source_algorithm_id?: string | null
  provider_version?: string | null
  license?: string | null
  documentation_url?: string | null
  execution_queue?: string
  aliases?: string[]
  scenario_tags?: string[]
  source_type: string
  owner_id: string
  visibility: string
  current_version: string
  version: string
  status: 'draft' | 'published' | 'disabled'
  enabled: boolean
  published: boolean
  handler: string
  input_ports: Array<Record<string, unknown>>
  output_ports: Array<Record<string, unknown>>
  parameter_schema: Record<string, unknown>
  supported_geometry_types: string[]
  supported_crs_modes: string[]
  execution_backend: string
  risk_level: string
  side_effect_level: string
  resource_class: string
  required_permissions: string[]
  tags: string[]
  validation_status: string
  validation_result: { valid: boolean; errors: string[]; warnings: string[] }
  runtime_requirements: {
    execution_backend?: string
    provider?: string
    source_algorithm_id?: string | null
    execution_queue?: string
    resource_class?: string
    runtime_status?: { status: string; reason?: string | null; capabilities?: Array<{ name: string; available: boolean }> }
  }
  schema_fingerprint: string
  updated_at?: string | null
}

interface AlgorithmPage {
  items: Algorithm[]
  total: number
  categories: string[]
  statuses: string[]
}

export interface AlgorithmProviderCapability {
  name: string
  available: boolean
  version?: string | null
  reason?: string | null
  algorithm_count?: number
  sample_algorithm_ids?: string[]
}

export interface ProviderAlgorithm {
  source_algorithm_id: string
  label: string
  description: string
  provider: string
  provider_version?: string | null
  input_ports: Array<Record<string, unknown>>
  output_ports: Array<Record<string, unknown>>
  parameter_schema: Record<string, unknown>
  documentation_url?: string | null
  license?: string | null
}

export interface AlgorithmImportDraft {
  id: string
  provider: string
  source_algorithm_id: string
  provider_version?: string | null
  suggested_name: string
  label: string
  description: string
  contract: ProviderAlgorithm
  status: 'pending' | 'reviewed' | 'rejected' | 'imported'
  owner_id: string
  created_at: string
  updated_at: string
}

const mockAlgorithms: Algorithm[] = [
  {
    id: 'vector.buffer',
    name: 'vector.buffer',
    label: '缓冲区',
    description: '对矢量图层执行受控距离缓冲。',
    category: 'vector',
    source_type: 'builtin',
    owner_id: 'system',
    visibility: 'public',
    current_version: 'v1',
    version: 'v1',
    status: 'published',
    enabled: true,
    published: true,
    handler: 'vector_tools.buffer',
    input_ports: [{ name: 'input', data_type: 'AnyVector' }],
    output_ports: [{ name: 'output', data_type: 'AnyVector' }],
    parameter_schema: { type: 'object', properties: { distance: { type: 'number' } } },
    supported_geometry_types: ['Point', 'LineString', 'Polygon'],
    supported_crs_modes: ['projected'],
    execution_backend: 'geopandas',
    risk_level: 'low',
    side_effect_level: 'creates_artifact',
    resource_class: 'cpu_light',
    required_permissions: ['gis.vector.execute'],
    tags: ['vector', 'geopandas'],
    validation_status: 'passed',
    validation_result: { valid: true, errors: [], warnings: [] },
    runtime_requirements: { execution_backend: 'geopandas', resource_class: 'cpu_light', runtime_status: { status: 'ready' } },
    schema_fingerprint: 'mock-buffer',
  },
  {
    id: 'raster.slope',
    name: 'raster.slope',
    label: '坡度',
    description: '基于 DEM 计算坡度栅格。',
    category: 'raster',
    source_type: 'builtin',
    owner_id: 'system',
    visibility: 'public',
    current_version: 'v1',
    version: 'v1',
    status: 'published',
    enabled: true,
    published: true,
    handler: 'raster_tools.slope',
    input_ports: [{ name: 'dem', data_type: 'DEM' }],
    output_ports: [{ name: 'output', data_type: 'AnyRaster' }],
    parameter_schema: { type: 'object' },
    supported_geometry_types: ['Polygon'],
    supported_crs_modes: ['projected'],
    execution_backend: 'rasterio',
    risk_level: 'low',
    side_effect_level: 'creates_artifact',
    resource_class: 'memory_heavy',
    required_permissions: ['gis.raster.execute'],
    tags: ['raster', 'dem'],
    validation_status: 'passed',
    validation_result: { valid: true, errors: [], warnings: [] },
    runtime_requirements: { execution_backend: 'rasterio', resource_class: 'memory_heavy', runtime_status: { status: 'ready' } },
    schema_fingerprint: 'mock-slope',
  },
]

export async function getAlgorithms(params: { query?: string; category?: string; status?: string } = {}): Promise<AlgorithmPage> {
  if (isApiMode()) return apiGet<AlgorithmPage>('/algorithms', { params })
  const query = params.query?.trim().toLowerCase() ?? ''
  const items = mockAlgorithms.filter(
    (item) =>
      (!query || `${item.id} ${item.label} ${item.description}`.toLowerCase().includes(query)) &&
      (!params.category || item.category === params.category) &&
      (!params.status || item.status === params.status),
  )
  return {
    items,
    total: items.length,
    categories: [...new Set(mockAlgorithms.map((item) => item.category))],
    statuses: [...new Set(mockAlgorithms.map((item) => item.status))],
  }
}

export async function getAlgorithm(id: string, version?: string): Promise<Algorithm> {
  if (isApiMode()) return apiGet<Algorithm>(`/algorithms/${encodeURIComponent(id)}`, version ? { params: { version } } : undefined)
  const item = mockAlgorithms.find((value) => value.id === id)
  if (!item) throw new Error('算法不存在')
  return item
}

export type AlgorithmRegistration = Pick<
  Algorithm,
  'name' | 'label' | 'description' | 'category' | 'version' | 'handler' | 'execution_backend' | 'resource_class'
> &
  Partial<
    Pick<
      Algorithm,
      | 'runtime_tool_name'
      | 'provider'
      | 'source_algorithm_id'
      | 'provider_version'
      | 'license'
      | 'documentation_url'
      | 'execution_queue'
      | 'aliases'
      | 'scenario_tags'
      | 'input_ports'
      | 'output_ports'
      | 'parameter_schema'
      | 'supported_geometry_types'
      | 'supported_crs_modes'
      | 'risk_level'
      | 'side_effect_level'
      | 'required_permissions'
      | 'tags'
      | 'source_type'
      | 'visibility'
    >
  >

export async function registerAlgorithm(payload: AlgorithmRegistration): Promise<Algorithm> {
  if (isApiMode()) return apiPost<Algorithm, AlgorithmRegistration>('/algorithms', payload)
  const item: Algorithm = { ...mockAlgorithms[0], ...payload, id: payload.name, status: 'draft', enabled: false, published: false }
  mockAlgorithms.push(item)
  return item
}

export async function publishAlgorithm(id: string, version: string): Promise<Algorithm> {
  if (isApiMode())
    return apiPost<Algorithm, Record<string, never>>(
      `/algorithms/${encodeURIComponent(id)}/versions/${encodeURIComponent(version)}/publish`,
      {},
    )
  const item = await getAlgorithm(id, version)
  item.status = 'published'
  item.enabled = true
  item.published = true
  return item
}

export async function disableAlgorithm(id: string, version: string): Promise<Algorithm> {
  if (isApiMode())
    return apiPost<Algorithm, Record<string, never>>(
      `/algorithms/${encodeURIComponent(id)}/versions/${encodeURIComponent(version)}/disable`,
      {},
    )
  const item = await getAlgorithm(id, version)
  item.status = 'disabled'
  item.enabled = false
  return item
}

export async function getAlgorithmProviders(params: { discover?: boolean; query?: string } = {}): Promise<AlgorithmProviderCapability[]> {
  if (!isApiMode()) return [{ name: 'python', available: true }]
  return apiGet<AlgorithmProviderCapability[]>('/algorithms/providers', { params })
}

export async function discoverProviderAlgorithms(
  provider: string,
  params: { query?: string; limit?: number } = {},
): Promise<{ provider: AlgorithmProviderCapability; items: ProviderAlgorithm[]; total: number }> {
  return apiGet(`/algorithms/providers/${encodeURIComponent(provider)}/algorithms`, { params })
}

export async function describeProviderAlgorithm(provider: string, sourceAlgorithmId: string): Promise<ProviderAlgorithm> {
  return apiGet(`/algorithms/providers/${encodeURIComponent(provider)}/describe`, {
    params: { source_algorithm_id: sourceAlgorithmId },
  })
}

export async function createProviderImportDraft(
  provider: string,
  sourceAlgorithmId: string,
  suggestedName?: string,
): Promise<AlgorithmImportDraft> {
  return apiPost(`/algorithms/providers/${encodeURIComponent(provider)}/imports`, {
    source_algorithm_id: sourceAlgorithmId,
    suggested_name: suggestedName,
  })
}
