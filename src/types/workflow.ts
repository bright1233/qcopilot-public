export interface WorkflowPortData {
  name: string
  dataType: string
  required: boolean
  multiple?: boolean
  description?: string
  geometryTypes?: string[]
  rasterTypes?: string[]
}

export interface WorkflowParameterDefinition {
  type?: 'string' | 'number' | 'integer' | 'boolean' | 'array'
  title?: string
  description?: string
  enum?: Array<string | number>
  items?: WorkflowParameterDefinition
  minItems?: number
  maxItems?: number
  default?: unknown
}

export interface WorkflowNodeData {
  nodeType?: 'tool' | 'subworkflow' | 'data'
  tool: string
  label: string
  category: string
  description?: string
  toolVersion?: string
  risk?: string
  inputs?: Record<string, unknown>
  params: Record<string, unknown>
  disabled?: boolean
  inputPorts?: WorkflowPortData[]
  outputPorts?: WorkflowPortData[]
  parameterDefinitions?: Record<string, WorkflowParameterDefinition>
  outputAliases?: Record<string, string>
  workflowOutputPorts?: string[]
  workflowId?: string
  workflowVersion?: number
  workflowInputPorts?: WorkflowPortData[]
  workflowOutputPortDefinitions?: WorkflowPortData[]
  runtimeToolName?: string
  provider?: string
  sourceAlgorithmId?: string
  providerVersion?: string | null
  executionQueue?: string
  scenarioTags?: string[]
  catalogDomain?: string
  catalogSubcategory?: string
  metadata?: Record<string, unknown>
  dataRef?: {
    layerId: string
    layerType?: string
    geometryType?: string
    crs?: string
    format?: string
    storageUri?: string
    bbox?: [number, number, number, number]
    featureCount?: number
  }
  outputLayers?: Record<
    string,
    {
      enabled?: boolean
      name?: string
      level?: 'intermediate' | 'final'
      visible?: boolean
    }
  >
}

export interface Workflow {
  id: string
  name: string
  description: string
  category: string
  nodes: number
  updatedAt: string
  creator: string
  status: '已发布' | '草稿' | '运行中' | '已归档'
  version?: number
  inputPorts?: WorkflowPortData[]
  outputPorts?: WorkflowPortData[]
  ownerId?: string
  visibility?: 'private' | 'public'
  isTemplate?: boolean
  scenarioTags?: string[]
  sourceType?: string
  isDemo?: boolean
  seedVersion?: string
}

export interface WorkflowExecution {
  id: string
  workflowId: string
  status: '成功' | '运行中' | '暂停' | '等待中' | '失败' | '已超时'
  startedAt: string
  duration: string
  progress?: number
  hasOutput?: boolean
  finishedAt?: string
  worker?: string
  artifactRefs?: string[]
}
