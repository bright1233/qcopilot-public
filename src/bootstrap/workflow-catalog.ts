import { apiGet, apiMode } from '@/api/client'
import { mockWorkflowNodes, mockWorkflows } from '@/mock/workflows'
import type { Workflow, WorkflowNodeData, WorkflowParameterDefinition, WorkflowPortData } from '@/types'

interface ApiWorkflow {
  id: string
  project_id: string
  name: string
  description: string
  category: string
  node_count: number
  updated_at: string
  creator: string
  status: Workflow['status']
  version: number
  owner_id?: string
  visibility?: 'private' | 'public'
  is_template?: boolean
  inputs?: unknown[]
  outputs?: unknown[]
  metadata?: Record<string, unknown>
  source_type?: string | null
  is_demo?: boolean
  seed_version?: string | null
}

interface WorkflowPage {
  items: ApiWorkflow[]
}

interface ApiToolPort {
  name: string
  data_type: string
  required?: boolean
  multiple?: boolean
  description?: string
  geometry_types?: string[]
  raster_types?: string[]
}

interface ApiParameterDefinition extends WorkflowParameterDefinition {
  default?: unknown
}

interface ApiGisTool {
  name: string
  version?: string
  label: string
  category: string
  description: string
  runtime_tool_name?: string | null
  provider?: string
  source_algorithm_id?: string | null
  provider_version?: string | null
  execution_queue?: string
  scenario_tags?: string[]
  catalog_domain?: string
  catalog_subcategory?: string
  risk_level?: string
  input_ports?: ApiToolPort[]
  output_ports?: ApiToolPort[]
  parameter_schema?: { properties?: Record<string, ApiParameterDefinition> }
}

const workflowStatusMap: Record<string, Workflow['status']> = {
  draft: '草稿',
  validated: '已发布',
  published: '已发布',
  archived: '已归档',
}

const mapWorkflowPort = (port: Record<string, unknown>): WorkflowPortData => ({
  name: String(port.name ?? 'input'),
  dataType: String(port.data_type ?? port.dataType ?? 'Artifact'),
  required: port.required !== false,
  multiple: Boolean(port.multiple),
  description: String(port.description ?? ''),
})

const mapWorkflow = (item: ApiWorkflow): Workflow => ({
  id: item.id,
  name: item.name,
  description: item.description,
  category: item.category,
  nodes: item.node_count,
  updatedAt: item.updated_at.replace('T', ' ').slice(0, 16),
  creator: item.creator,
  status: workflowStatusMap[item.status] ?? '草稿',
  version: item.version,
  ownerId: item.owner_id,
  visibility: item.visibility,
  isTemplate: item.is_template,
  scenarioTags: (item.metadata?.scenario_tags as string[] | undefined) ?? [],
  sourceType: item.source_type ?? undefined,
  isDemo: item.is_demo ?? false,
  seedVersion: item.seed_version ?? undefined,
  inputPorts: (item.inputs ?? []).map((port) => mapWorkflowPort(port as Record<string, unknown>)),
  outputPorts: (item.outputs ?? []).map((port) => mapWorkflowPort(port as Record<string, unknown>)),
})

const mapToolPort = (port: ApiToolPort): WorkflowPortData => ({
  name: port.name,
  dataType: port.data_type,
  required: port.required ?? true,
  multiple: port.multiple ?? false,
  description: port.description ?? '',
  geometryTypes: port.geometry_types ?? [],
  rasterTypes: port.raster_types ?? [],
})

const loadWorkflowsApi = async (projectId?: string, includeArchived = false, pageSize = 20): Promise<Workflow[]> => {
  const params = new URLSearchParams()
  if (projectId) params.set('project_id', projectId)
  if (includeArchived) params.set('include_archived', 'true')
  params.set('page_size', String(Math.min(100, Math.max(1, pageSize))))
  const query = params.toString() ? `?${params.toString()}` : ''
  const page = await apiGet<WorkflowPage>(`/workflows${query}`)
  return page.items.map(mapWorkflow)
}

const loadWorkflowsMock = async (projectId?: string): Promise<Workflow[]> =>
  projectId === undefined || projectId === 'project_001' ? [...mockWorkflows] : []

const loadNodeLibraryApi = async (): Promise<WorkflowNodeData[]> => {
  const tools = await apiGet<ApiGisTool[]>('/gis-tools')
  return tools.map((tool) => ({
    tool: tool.name,
    label: tool.label,
    category: tool.category === 'vector' || tool.category === 'raster' ? '空间分析' : tool.category,
    description: tool.description,
    runtimeToolName: tool.runtime_tool_name ?? tool.name,
    provider: tool.provider ?? 'python',
    sourceAlgorithmId: tool.source_algorithm_id ?? tool.name,
    providerVersion: tool.provider_version ?? null,
    executionQueue: tool.execution_queue ?? 'gis.default',
    metadata: {
      provider: tool.provider ?? 'python',
      sourceAlgorithmId: tool.source_algorithm_id ?? tool.name,
      providerVersion: tool.provider_version ?? null,
      executionQueue: tool.execution_queue ?? 'gis.default',
    },
    scenarioTags: tool.scenario_tags ?? [],
    catalogDomain: tool.catalog_domain ?? undefined,
    catalogSubcategory: tool.catalog_subcategory ?? undefined,
    toolVersion: tool.version ?? 'v1',
    risk: tool.risk_level ?? 'low',
    inputPorts: (tool.input_ports ?? []).map(mapToolPort),
    outputPorts: (tool.output_ports ?? []).map(mapToolPort),
    parameterDefinitions: tool.parameter_schema?.properties ?? {},
    params: Object.fromEntries(
      Object.entries(tool.parameter_schema?.properties ?? {}).map(([key, value]) => [
        key,
        value.default ?? (value.type === 'array' ? [] : ''),
      ]),
    ),
  }))
}

const loadNodeLibraryMock = async (): Promise<WorkflowNodeData[]> => [...mockWorkflowNodes]

/** Catalog mode is chosen once at bootstrap; services only consume this contract. */
export const workflowCatalogProvider =
  apiMode === 'api'
    ? { getWorkflows: loadWorkflowsApi, getNodeLibrary: loadNodeLibraryApi }
    : { getWorkflows: loadWorkflowsMock, getNodeLibrary: loadNodeLibraryMock }
