import { mockExecutions } from '@/mock/workflows'
import { apiDelete, apiGet, apiPatch, apiPost, isApiMode } from '@/api/client'
import { workflowCatalogProvider } from '@/bootstrap/workflow-catalog'
import type { Workflow, WorkflowExecution, WorkflowNodeData } from '@/types'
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
  nodes: unknown[]
  edges: unknown[]
  inputs?: unknown[]
  outputs: unknown[]
  metadata?: Record<string, unknown>
  source_type?: string | null
  is_demo?: boolean
  seed_version?: string | null
}
interface ApiWorkflowRun {
  run_id: string
  workflow_id: string
  status: string
  progress: number
  artifacts?: Record<string, unknown>
  started_at?: string | null
  completed_at?: string | null
  duration_ms?: number | null
  worker_name?: string | null
}
export interface WorkflowRunResponse {
  run_id: string
  status: string
  progress: number
  artifacts: Record<string, unknown>
  layers: Array<{ id: string; name: string; layer_type: string; metadata?: Record<string, unknown> }>
  error?: string | null
  node_statuses?: Record<string, string>
  events?: Array<{ event_type: string; data: Record<string, unknown>; sequence?: number }>
}
export interface WorkflowDraftResponse {
  draft_id: string
  project_id: string
  workflow_id?: string | null
  planning_audit_id?: string | null
  conversation_id?: string | null
  task_id?: string | null
  name: string
  description: string
  workflow: WorkflowDefinitionPayload
  revision: number
  status: string
  updated_at?: string | null
}
export interface WorkflowDefinitionPayload {
  workflow_id: string
  version: number
  name: string
  description: string
  project_id: string
  inputs: unknown[]
  nodes: unknown[]
  edges: unknown[]
  outputs: unknown[]
  metadata: Record<string, unknown>
  created_by: string
  source_type: string
}
export interface WorkflowValidationResponse {
  valid: boolean
  issues: Array<{ code: string; message: string; severity?: 'error' | 'warning' | 'info'; node_id?: string }>
  requires_confirmation?: boolean
}
export interface WorkflowDetailResponse extends ApiWorkflow {}
export async function getWorkflows(projectId?: string, includeArchived = false, pageSize = 20): Promise<Workflow[]> {
  return workflowCatalogProvider.getWorkflows(projectId, includeArchived, pageSize)
}
export async function getWorkflowModels(projectId?: string): Promise<Workflow[]> {
  const workflows = await getWorkflows(projectId, false, 100)
  return workflows.filter((workflow) => workflow.status === '已发布')
}
export async function getWorkflowDetail(workflowId: string): Promise<WorkflowDetailResponse> {
  if (!isApiMode()) throw new Error('工作流详情仅在 API 模式下从服务端读取')
  return apiGet<WorkflowDetailResponse>(`/workflows/${encodeURIComponent(workflowId)}`)
}
export async function saveWorkflow(workflow: WorkflowDefinitionPayload): Promise<WorkflowDefinitionPayload> {
  if (!isApiMode()) throw new Error('工作流版本保存仅在 API 模式下可用')
  return apiPost<WorkflowDefinitionPayload, WorkflowDefinitionPayload>('/workflows', workflow)
}
export interface WorkflowPlanningResponse {
  status: 'ready' | 'needs_input' | 'ambiguous' | 'unsupported'
  source?: 'reused' | 'generated'
  workflow?: WorkflowDefinitionPayload | null
  validation?: WorkflowValidationResponse | null
  candidates?: Array<Record<string, unknown>>
  reused_workflow_id?: string | null
  reused_workflow_version?: number | null
  missing_inputs?: string[]
  questions?: string[]
  assumptions?: string[]
  message?: string
  planning_engine?: string
  planning_audit_id?: string | null
  repair_attempts?: number
}
export async function planWorkflow(
  goal: string,
  projectId: string,
  selectedLayers: unknown[] = [],
  conversationId?: string,
  preferredWorkflowId?: string,
): Promise<WorkflowPlanningResponse> {
  if (!isApiMode()) throw new Error('工作流规划仅在 API 模式下可用')
  return apiPost<WorkflowPlanningResponse, Record<string, unknown>>('/workflows/plan', {
    goal,
    project_id: projectId,
    selected_layers: selectedLayers,
    conversation_id: conversationId,
    preferred_workflow_id: preferredWorkflowId,
  })
}
export async function createWorkflowDraft(
  workflow: WorkflowDefinitionPayload,
  draftId?: string | null,
  conversationId?: string | null,
  taskId?: string | null,
  planningAuditId?: string | null,
): Promise<WorkflowDraftResponse> {
  if (!isApiMode()) throw new Error('工作流草稿持久化仅在 API 模式下可用')
  return apiPost<WorkflowDraftResponse, Record<string, unknown>>('/workflows/drafts', {
    project_id: workflow.project_id,
    workflow,
    draft_id: draftId ?? undefined,
    planning_audit_id: planningAuditId ?? undefined,
    conversation_id: conversationId ?? undefined,
    task_id: taskId ?? undefined,
  })
}
export async function getWorkflowDraft(draftId: string): Promise<WorkflowDraftResponse> {
  if (!isApiMode()) throw new Error('工作流草稿读取仅在 API 模式下可用')
  return apiGet<WorkflowDraftResponse>(`/workflows/drafts/${encodeURIComponent(draftId)}`)
}
export async function updateWorkflowDraft(
  draftId: string,
  workflow: WorkflowDefinitionPayload,
  expectedRevision: number,
): Promise<WorkflowDraftResponse> {
  if (!isApiMode()) throw new Error('工作流草稿保存仅在 API 模式下可用')
  return apiPatch<WorkflowDraftResponse, { workflow: WorkflowDefinitionPayload; expected_revision: number }>(
    `/workflows/drafts/${encodeURIComponent(draftId)}`,
    { workflow, expected_revision: expectedRevision },
  )
}
export async function archiveWorkflow(workflowId: string): Promise<void> {
  if (!isApiMode()) throw new Error('工作流归档仅在 API 模式下可用')
  await apiDelete<{ id: string; status: string }>(`/workflows/${encodeURIComponent(workflowId)}`)
}
export async function copyWorkflow(workflowId: string): Promise<WorkflowDetailResponse> {
  if (!isApiMode()) throw new Error('工作流复制仅在 API 模式下可用')
  return apiPost<WorkflowDetailResponse, Record<string, never>>(`/workflows/${encodeURIComponent(workflowId)}/copy`, {})
}
export async function publishWorkflow(workflowId: string): Promise<WorkflowDetailResponse> {
  if (!isApiMode()) throw new Error('工作流发布仅在 API 模式下可用')
  return apiPost<WorkflowDetailResponse, Record<string, never>>(`/workflows/${encodeURIComponent(workflowId)}/publish`, {})
}
export async function restoreWorkflow(workflowId: string): Promise<WorkflowDetailResponse> {
  if (!isApiMode()) throw new Error('工作流恢复仅在 API 模式下可用')
  return apiPost<WorkflowDetailResponse, Record<string, never>>(`/workflows/${encodeURIComponent(workflowId)}/restore`, {})
}
const mapRunStatus = (status: string): WorkflowExecution['status'] =>
  status === 'completed'
    ? '成功'
    : status === 'timed_out'
      ? '已超时'
      : status === 'failed' || status === 'cancelled'
        ? '失败'
        : status === 'paused'
          ? '暂停'
          : status === 'waiting_user' || status === 'waiting_dependency'
            ? '等待中'
            : '运行中'
export async function getWorkflowExecutions(projectId?: string): Promise<WorkflowExecution[]> {
  if (!isApiMode()) return [...mockExecutions]
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
  const runs = await apiGet<ApiWorkflowRun[]>(`/workflow-runs${query}`)
  return runs.map((run) => ({
    id: run.run_id,
    workflowId: run.workflow_id,
    status: mapRunStatus(run.status),
    startedAt: run.started_at?.replace('T', ' ').slice(0, 19) ?? '—',
    duration: run.duration_ms === null || run.duration_ms === undefined ? '—' : `${(run.duration_ms / 1000).toFixed(1)}s`,
    progress: run.progress,
    hasOutput: Object.keys(run.artifacts ?? {}).length > 0,
    finishedAt: run.completed_at?.replace('T', ' ').slice(0, 19) ?? undefined,
    worker: run.worker_name ?? undefined,
    artifactRefs: Object.values(run.artifacts ?? {})
      .map((item) => String((item as { id?: unknown })?.id ?? ''))
      .filter(Boolean),
  }))
}

export async function getWorkflowRunEvents(
  runId: string,
  afterSequence = 0,
): Promise<Array<{ event_type: string; data: Record<string, unknown>; created_at?: string; sequence?: number }>> {
  if (!isApiMode()) return []
  const result = await apiGet<{
    run_id: string
    items: Array<{ event_type: string; data: Record<string, unknown>; created_at?: string; sequence?: number }>
  }>(`/workflow-runs/${runId}/events?after_sequence=${afterSequence}`)
  return result.items
}
export async function getWorkflowRun(runId: string): Promise<WorkflowRunResponse> {
  if (!isApiMode()) throw new Error('工作流运行状态读取仅在 API 模式下可用')
  return apiGet<WorkflowRunResponse>(`/workflow-runs/${encodeURIComponent(runId)}`)
}

export async function cancelWorkflowRun(runId: string): Promise<WorkflowRunResponse> {
  if (!isApiMode()) throw new Error('工作流运行控制需要 API 模式')
  return apiPost<WorkflowRunResponse, Record<string, never>>(`/workflow-runs/${encodeURIComponent(runId)}/cancel`, {})
}

export async function pauseWorkflowRun(runId: string): Promise<WorkflowRunResponse> {
  if (!isApiMode()) throw new Error('工作流运行控制需要 API 模式')
  return apiPost<WorkflowRunResponse, Record<string, never>>(`/workflow-runs/${encodeURIComponent(runId)}/pause`, {})
}

export async function resumeWorkflowRun(runId: string): Promise<WorkflowRunResponse> {
  if (!isApiMode()) throw new Error('工作流运行控制需要 API 模式')
  return apiPost<WorkflowRunResponse, Record<string, never>>(`/workflow-runs/${encodeURIComponent(runId)}/resume`, {})
}
export async function getWorkflowNodeLibrary(): Promise<WorkflowNodeData[]> {
  return workflowCatalogProvider.getNodeLibrary()
}
export async function executeWorkflow(
  workflow: WorkflowDefinitionPayload,
  confirmed = true,
  options: { selectedLayers?: unknown[]; inputValues?: Record<string, unknown>; taskId?: string } = {},
): Promise<WorkflowRunResponse> {
  if (!isApiMode()) {
    const runId = `workflow_run_${Date.now().toString(36)}`
    return {
      run_id: runId,
      status: 'completed',
      progress: 100,
      artifacts: {},
      layers: [
        {
          id: `workflow-layer-${Date.now().toString(36)}`,
          name: `${workflow.name}结果`,
          layer_type: 'vector',
          metadata: {
            source: 'workspace-demo-execution',
            workflow_id: workflow.workflow_id,
            feature_key: 'prediction',
          },
        },
      ],
    }
  }
  return apiPost<
    WorkflowRunResponse,
    {
      workflow: WorkflowDefinitionPayload
      project_id: string
      confirmed: boolean
      selected_layers: unknown[]
      input_values: Record<string, unknown>
      task_id?: string
    }
  >('/workflows/execute', {
    workflow,
    project_id: workflow.project_id,
    confirmed,
    selected_layers: options.selectedLayers ?? [],
    input_values: options.inputValues ?? {},
    task_id: options.taskId,
  })
}
export async function validateWorkflow(
  workflow: WorkflowDefinitionPayload,
  options: { selectedLayers?: unknown[]; confirmed?: boolean } = {},
): Promise<WorkflowValidationResponse> {
  if (!isApiMode()) {
    const nodeIds = new Set(workflow.nodes.map((node) => String((node as { id?: unknown }).id ?? '')))
    const issues: WorkflowValidationResponse['issues'] = []
    if (!workflow.nodes.length) issues.push({ code: 'NO_NODES', message: '工作流至少需要一个节点', severity: 'error' })
    for (const edge of workflow.edges as Array<{ source_node_id?: string; target_node_id?: string }>) {
      if (!nodeIds.has(String(edge.source_node_id ?? '')) || !nodeIds.has(String(edge.target_node_id ?? ''))) {
        issues.push({ code: 'EDGE_ENDPOINT_MISSING', message: '连线引用了不存在的节点', severity: 'error' })
      }
    }
    return { valid: !issues.some((issue) => issue.severity === 'error'), issues }
  }
  return apiPost<WorkflowValidationResponse, { workflow: WorkflowDefinitionPayload; selected_layers: unknown[]; confirmed: boolean }>(
    '/workflows/validate',
    {
      workflow,
      selected_layers: options.selectedLayers ?? [],
      confirmed: options.confirmed ?? false,
    },
  )
}
