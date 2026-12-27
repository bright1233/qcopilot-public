import type { LayerItem } from './shared'

export type CopilotMode = 'chat' | 'query' | 'rag' | 'workflow' | 'report'

export type CopilotMessageType =
  | 'text'
  | 'status'
  | 'query_result'
  | 'layer_result'
  | 'rag_answer'
  | 'citation'
  | 'workflow_plan'
  | 'workflow_execution'
  | 'report_task'
  | 'mcp_tool'
  | 'confirmation'
  | 'response'
  | 'error'

export type CopilotEventType =
  | 'task.start'
  | 'mode.resolved'
  | 'router.start'
  | 'router.result'
  | 'planner.start'
  | 'planner.result'
  | 'planner.validation'
  | 'tool.start'
  | 'tool.progress'
  | 'tool.complete'
  | 'tool.error'
  | 'message.delta'
  | 'query.result'
  | 'layer.created'
  | 'rag.citation'
  | 'rag.query.analyzed'
  | 'rag.kb.resolved'
  | 'rag.vector.completed'
  | 'rag.lexical.completed'
  | 'rag.fusion.completed'
  | 'rag.rerank.completed'
  | 'rag.evidence.ready'
  | 'rag.citation.ready'
  | 'rag.answer.delta'
  | 'rag.complete'
  | 'workflow.generated'
  | 'user.confirmation.required'
  | 'task.waiting_user'
  | 'task.resumed'
  | 'artifact.created'
  | 'message.complete'
  | 'workflow.node.start'
  | 'workflow.node.complete'
  | 'report.progress'
  | 'mcp.tool.start'
  | 'mcp.tool.complete'
  | 'task.complete'
  | 'task.timed_out'
  | 'task.error'
  | 'conversation.updated'

export interface QueryResultPayload {
  title: string
  layerName: string
  layerId: string
  resultType: string
  area: string
  min: string
  max: string
  count: string
  description: string
  requiresConfirmation?: boolean
  planHash?: string
  question?: string
  regionHints?: string[]
  queryMessage?: string
  resultId?: string
  queryType?: string
  columns?: Array<{ name: string; displayName?: string }>
  rows?: Array<Record<string, unknown>>
  totalReturned?: number
  truncated?: boolean
  statistics?: Record<string, number | string>
  featureEndpoint?: string
  spatial?: { geometryType: string; srid: number; featureCount: number; bbox?: number[] }
  queryPlan?: {
    query_type?: string
    data_source_id?: string
    base_table?: string
    joins?: Array<{ table?: string; alias?: string; relation?: string; on?: string }>
    filters?: Array<{ table?: string; column?: string; operator?: string; value?: unknown; value2?: unknown }>
    projections?: Array<{ column?: string; alias?: string; aggregate?: string }>
    group_by?: string[]
    order_by?: Array<{ table?: string; column?: string; direction?: string }>
    spatial_plan?: {
      relation?: string
      source_table?: string
      source_geometry?: string
      target_table?: string
      target_geometry?: string
      distance_meters?: number
      target_srid?: number
      target_geometry_wkt?: string
    }
    limit?: number
    output_type?: string
    explanation?: string
  }
}

export interface StatusPayload {
  title: string
  steps: Array<{ label: string; done: boolean }>
}

export interface RagAnswerPayload {
  title: string
  answer: string
  noEvidence?: boolean
  warnings?: string[]
  answerValidation?: Record<string, unknown>
  sources: Array<{
    title: string
    page: string
    type: string
    knowledgeBase?: string
    chunk?: string
  }>
}

export interface WorkflowPlanPayload {
  title: string
  summary?: string
  draftId?: string
  workflowId?: string
  revision?: number
  projectId?: string
  sourceTaskId?: string
  conversationId?: string
  definition?: Record<string, unknown>
  /**
   * A task plan and an executable workflow are different artifacts.  The
   * assistant may return the former before the workflow generator has enough
   * inputs to produce a validated DAG.
   */
  definitionStatus?: 'ready' | 'invalid' | 'pending'
  canOpenWorkbench?: boolean
  validationStatus?: 'valid' | 'invalid' | 'pending'
  planningStatus?: 'ready' | 'needs_input' | 'ambiguous' | 'unsupported'
  planningGoal?: string
  planningSource?: 'reused' | 'generated'
  sourceWorkflowId?: string
  sourceWorkflowVersion?: number
  planningMessage?: string
  planningAuditId?: string
  repairAttempts?: number
  missingInputs?: string[]
  candidateWorkflows?: Array<{
    workflowId: string
    version: number
    name: string
    score: number
    reasons: string[]
    usable: boolean
    coveredOperations?: string[]
    missingOperations?: string[]
    coverageScore?: number
  }>
  validationErrors?: Array<{ code?: string; message: string; nodeId?: string }>
  steps: Array<{ index: number; label: string; detail: string }>
  estimatedTime: string
}

export interface WorkflowExecutionPayload {
  title: string
  runId?: string
  workflowId?: string
  steps: Array<{ label: string; status: 'completed' | 'running' | 'pending' }>
  progress: number
}

export interface WorkflowDraftSummary {
  id: string
  workflowId?: string | null
  projectId: string
  conversationId?: string | null
  taskId?: string | null
  revision: number
  status: 'editing' | 'validated' | 'saved' | 'executed' | 'discarded'
  validationStatus: 'valid' | 'invalid' | 'pending'
  validationErrors: Array<{ code?: string; message: string; nodeId?: string }>
}

export interface ReportTaskPayload {
  taskId?: string
  runId?: string
  planId?: string
  reportId?: string
  projectId?: string
  template: string
  project: string
  boundSources: string[]
  progress: number
  missingRequirements?: string[]
  requiresGeneration?: boolean
  status?: 'pending' | 'running' | 'waiting_dependency' | 'waiting_user' | 'completed' | 'failed' | 'cancelled'
  chapters: Array<{
    title: string
    status: 'completed' | 'running' | 'waiting_dependency' | 'waiting_user' | 'failed' | 'pending'
    progress: number
  }>
}

export interface McpToolPayload {
  server: string
  tool: string
  input: string
  status: 'running' | 'completed'
  output?: string
}

export type UnifiedResponseStatus = 'running' | 'completed' | 'failed' | 'waiting_user'

export type UnifiedResponseSection =
  | { id: string; type: 'query_result'; payload: QueryResultPayload }
  | { id: string; type: 'rag_answer'; payload: RagAnswerPayload }
  | { id: string; type: 'workflow_plan'; payload: WorkflowPlanPayload }
  | { id: string; type: 'workflow_execution'; payload: WorkflowExecutionPayload }
  | { id: string; type: 'report_task'; payload: ReportTaskPayload }
  | { id: string; type: 'mcp_tool'; payload: McpToolPayload }
  | { id: string; type: 'confirmation'; payload: ConfirmationPayload }
  | { id: string; type: 'error'; content: string }

export interface UnifiedAnswerPayload {
  taskId: string
  mode: CopilotMode
  status: UnifiedResponseStatus
  content: string
  progress: number
  sections: UnifiedResponseSection[]
  error?: string
}

export interface ConfirmationPayload {
  taskId: string
  title: string
  question?: string
  plan?: {
    plan_id?: string
    goal?: string
    summary?: string
    steps?: Array<{ id?: string; order?: number; action?: string; description?: string; tool_name?: string }>
  }
}

export interface CopilotMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  type: CopilotMessageType
  content?: string
  payload?:
    | QueryResultPayload
    | StatusPayload
    | RagAnswerPayload
    | WorkflowPlanPayload
    | WorkflowExecutionPayload
    | ReportTaskPayload
    | McpToolPayload
    | ConfirmationPayload
    | UnifiedAnswerPayload
  createdAt: string
  taskId?: string
}

export interface ConversationSummary {
  id: string
  projectId: string
  title: string
  mode: CopilotMode
  status: 'active' | 'archived'
  createdAt: string
  updatedAt: string
  lastMessageAt?: string | null
  messageCount?: number
  taskCount?: number
  pinned?: boolean
  titleSource?: 'initial' | 'auto' | 'manual'
  titleStatus?: 'pending' | 'generating' | 'generated' | 'manual' | 'failed'
}

export interface Task {
  id: string
  projectId: string
  conversationId?: string
  type: 'chat' | 'query' | 'rag' | 'workflow' | 'report' | 'mcp' | 'auto'
  status:
    'pending' | 'routing' | 'planning' | 'waiting_user' | 'running' | 'synthesizing' | 'completed' | 'failed' | 'cancelled' | 'timed_out'
  progress: number
  message?: string
  startedAt?: string
  completedAt?: string
  userMessage?: string
}

export interface CopilotEvent {
  type: CopilotEventType
  data?: {
    task?: Task
    taskPatch?: Partial<Task>
    message?: CopilotMessage
    delta?: string
    messageId?: string
    mode?: CopilotMode
    capability?: CopilotMode
    progress?: number
    label?: string
    resultLayer?: LayerItem
    confirmation?: ConfirmationPayload
    conversationId?: string
    taskId?: string
    eventId?: string
    sequence?: number
    conversationTitle?: string
    conversationUpdatedAt?: string
  }
}

export interface MockCopilotResponse {
  messages: CopilotMessage[]
  addableLayer?: LayerItem
}
