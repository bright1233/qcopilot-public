import {
  apiBaseUrl,
  apiClient,
  apiFetch,
  apiGet,
  apiPost,
  apiRequestHeaders,
  assertApiRuntimeConfig,
  isApiMode,
  type ApiEnvelope,
} from '@/api/client'
import { readSse } from '@/api/sse'

export interface MissionListItem {
  id: string
  project_id: string
  title: string
  goal: string
  status: string
  current_version: number
  created_at: string
  updated_at: string
  latest_run?: {
    id: string
    status: string
    task_id?: string | null
    current_step_id?: string | null
    updated_at: string
    error_code?: string | null
  } | null
}

export interface MissionResolutionResponse {
  classification: 'direct' | 'single_capability' | 'mission'
  capabilities: string[]
  reason: string
  requires_human_gate: boolean
}

export interface MissionStartRequest {
  calls_by_step: Record<string, Array<{ tool_id: string; params?: Record<string, unknown>; confirmed?: boolean }>>
  context: Record<string, unknown>
  permission_snapshot: { project_id: string; allowed_tool_ids: string[]; [key: string]: unknown }
  input_refs_by_step?: Record<string, unknown[]>
}

export interface MissionPlanPayload {
  mission_goal: string
  project_id: string
  plan_version?: number
  steps: Array<{
    step_id: string
    step_type: 'data' | 'knowledge' | 'gis' | 'mcp' | 'report' | 'decision' | 'human_review' | 'finalize'
    agent_id: string
    goal: string
    dependencies?: string[]
    allowed_tools?: string[]
    input_refs?: string[]
    output_contract: Record<string, unknown>
    evidence_policy?: Record<string, unknown>
    budget?: Record<string, unknown>
    confirmation_policy?: Record<string, unknown>
    optional?: boolean
  }>
  budget: Record<string, unknown>
  confirmation_policy?: Record<string, unknown>
  metadata?: Record<string, unknown>
}

export interface MissionCreateResponse {
  mission_id: string
  run_id: string
  status: string
}

export interface MissionSnapshot {
  mission: {
    id: string
    project_id: string
    goal: string
    status: string
    metadata?: Record<string, unknown>
  }
  run: {
    id: string
    mission_id: string
    status: string
    plan_version: number
    task_id?: string | null
    current_step_id?: string | null
    cancel_requested?: boolean
    error_code?: string | null
    error_message?: string | null
  }
  steps: Record<
    string,
    {
      id: string
      step_id: string
      status: string
      attempt: number
      output?: Record<string, unknown> | null
      error_code?: string | null
    }
  >
}

export interface MissionEvent {
  sequence: number
  event_type: string
  mission_run_id?: string
  data: Record<string, unknown>
  created_at: string
}

export interface MissionEvidencePanel {
  run_id: string
  project_id: string
  context_items: Array<Record<string, unknown>>
  evidence: Array<Record<string, unknown>>
  decisions: Array<Record<string, unknown>>
  conflicts: Array<Record<string, unknown>>
  artifacts: Array<Record<string, unknown>>
  budget_usage: Record<string, number>
}

export async function getMissions(projectId: string): Promise<MissionListItem[]> {
  if (!isApiMode()) return []
  const result = await apiGet<{ items: MissionListItem[] }>('/missions', { params: { project_id: projectId } })
  return result.items
}

export async function getMission(missionId: string): Promise<Record<string, unknown>> {
  return apiGet<Record<string, unknown>>(`/missions/${encodeURIComponent(missionId)}`)
}

export async function getMissionRun(runId: string, projectId?: string): Promise<MissionSnapshot> {
  return apiGet<MissionSnapshot>(`/missions/runs/${encodeURIComponent(runId)}`, {
    headers: projectId ? { 'X-Project-Id': projectId } : undefined,
  })
}

export async function getMissionEvents(runId: string, afterSequence = 0): Promise<MissionEvent[]> {
  const result = await apiGet<{ run_id: string; items: MissionEvent[] }>(`/missions/runs/${encodeURIComponent(runId)}/events`, {
    params: { after_sequence: afterSequence },
  })
  return result.items
}

export interface MissionEvidencePanelData {
  run_id: string
  project_id: string
  context_items: Array<{
    item_type: string
    key: string
    summary: string
    value: Record<string, unknown>
    source_ref?: Record<string, unknown> | null
  }>
  evidence: Array<{ id: string; summary: string; validity: string; ref: Record<string, unknown> }>
  decisions: Array<{
    id: string
    decision_type: string
    decision: string
    reason_summary: string
    made_by: string
    source_refs: Array<Record<string, unknown>>
  }>
  conflicts: Array<{
    id: string
    conflict_type: string
    status: string
    resolution?: string | null
    source_a: Record<string, unknown>
    source_b: Record<string, unknown>
  }>
  artifacts: Array<{
    id: string
    artifact_type: string
    artifact_ref: Record<string, unknown>
    source_runtime: string
    source_run_id?: string | null
    created_at: string
  }>
  budget_usage: Record<string, number>
}

export async function getMissionEvidence(runId: string, projectId?: string): Promise<MissionEvidencePanelData> {
  return apiGet<MissionEvidencePanelData>(`/missions/runs/${encodeURIComponent(runId)}/evidence`, {
    headers: projectId ? { 'X-Project-Id': projectId } : undefined,
  })
}

export async function controlMissionRun(
  runId: string,
  action: 'pause' | 'resume' | 'cancel',
  payload?: Record<string, unknown>,
): Promise<unknown> {
  const path = `/missions/runs/${encodeURIComponent(runId)}/${action}`
  if (action === 'resume' && !payload) {
    const response = await apiClient.post<ApiEnvelope<unknown>>(path)
    if (response.data.code !== 0) throw new Error(response.data.message)
    return response.data.data
  }
  return apiPost<unknown, Record<string, unknown>>(path, payload ?? {})
}

export async function retryMissionRun(runId: string, stepId?: string): Promise<unknown> {
  return apiPost<unknown, Record<string, unknown>>(`/missions/runs/${encodeURIComponent(runId)}/retry`, stepId ? { step_id: stepId } : {})
}

export interface MissionEventStream {
  close: () => void
}

export function openMissionEventStream(
  runId: string,
  afterSequence: number,
  onEvent: (event: MissionEvent) => void,
  onError?: (error: Error) => void,
): MissionEventStream {
  if (!isApiMode()) throw new Error('Mission 实时事件需要 API 模式')
  assertApiRuntimeConfig()
  const controller = new AbortController()
  const terminalEvents = new Set(['mission.completed', 'mission.failed', 'mission.cancelled'])
  const maxReconnects = 3
  let cursor = Math.max(0, afterSequence)

  const waitBeforeReconnect = async (attempt: number): Promise<void> => {
    await new Promise<void>((resolve, reject) => {
      const timer = window.setTimeout(resolve, 300 * 2 ** attempt)
      const onAbort = (): void => {
        window.clearTimeout(timer)
        reject(new DOMException('The operation was aborted.', 'AbortError'))
      }
      controller.signal.addEventListener('abort', onAbort, { once: true })
    })
  }

  void (async (): Promise<void> => {
    let reconnects = 0
    try {
      while (!controller.signal.aborted) {
        try {
          const response = await apiFetch(
            `${apiBaseUrl}/missions/runs/${encodeURIComponent(runId)}/events/stream?after_sequence=${cursor}`,
            {
              headers: apiRequestHeaders({ Accept: 'text/event-stream', 'Last-Event-ID': String(cursor) }),
              signal: controller.signal,
            },
          )
          if (!response.body) throw new Error('Mission 事件流没有返回可读取的数据')
          const reader = response.body.getReader()
          const decoder = new TextDecoder()
          let buffer = ''
          while (!controller.signal.aborted) {
            const { value, done } = await reader.read()
            if (done) break
            buffer += decoder.decode(value, { stream: true })
            const frames = buffer.split('\n\n')
            buffer = frames.pop() ?? ''
            for (const frame of frames) {
              const eventName =
                frame
                  .split('\n')
                  .find((line) => line.startsWith('event: '))
                  ?.slice(7)
                  .trim() ?? ''
              const dataLine = frame.split('\n').find((line) => line.startsWith('data: '))
              if (!dataLine) continue
              const event = JSON.parse(dataLine.slice(6)) as MissionEvent
              cursor = Math.max(cursor, event.sequence)
              onEvent(event)
              if (terminalEvents.has(eventName)) return
            }
          }
          if (controller.signal.aborted) return
          if (reconnects >= maxReconnects) throw new Error('Mission 事件流意外结束，已达到最大重连次数')
          await waitBeforeReconnect(reconnects++)
        } catch (error) {
          if (controller.signal.aborted) return
          if (reconnects >= maxReconnects) throw error
          await waitBeforeReconnect(reconnects++)
        }
      }
    } catch (error) {
      if (!controller.signal.aborted) onError?.(error instanceof Error ? error : new Error('Mission 事件流失败'))
    }
  })()
  return { close: () => controller.abort() }
}

// Compatibility API used by the Copilot panel. The Mission management pages
// above use the richer typed helpers, while the chat flow keeps its original
// project-scoped request contract.
export const resolveMission = async (message: string, projectId: string): Promise<MissionResolutionResponse> => {
  if (!isApiMode()) return { classification: 'direct', capabilities: [], reason: '本地预览模式', requires_human_gate: false }
  return apiPost<MissionResolutionResponse, { message: string; project_id: string }>(
    '/missions/resolve',
    { message, project_id: projectId },
    { headers: { 'X-Project-Id': projectId } },
  )
}

export const listMissions = async (projectId: string): Promise<{ items: Array<Record<string, unknown>> }> =>
  apiGet(`/missions?project_id=${encodeURIComponent(projectId)}`, { headers: { 'X-Project-Id': projectId } })

export const createMission = async (plan: MissionPlanPayload, title: string): Promise<MissionCreateResponse> =>
  apiPost<MissionCreateResponse, { plan: MissionPlanPayload; title: string }>(
    '/missions',
    { plan, title },
    { headers: { 'X-Project-Id': plan.project_id } },
  )

export const startMission = async (runId: string, request: MissionStartRequest): Promise<Record<string, unknown>> =>
  apiPost(`/missions/runs/${encodeURIComponent(runId)}/start`, request, {
    headers: { 'X-Project-Id': String(request.permission_snapshot.project_id) },
  })

export const pauseMission = async (runId: string, projectId: string): Promise<Record<string, unknown>> =>
  apiPost(`/missions/runs/${encodeURIComponent(runId)}/pause`, {}, { headers: { 'X-Project-Id': projectId } })

export const resumeMission = async (runId: string, projectId: string): Promise<Record<string, unknown>> => {
  const response = await apiClient.post<ApiEnvelope<Record<string, unknown>>>(
    `/missions/runs/${encodeURIComponent(runId)}/resume`,
    undefined,
    { headers: { 'X-Project-Id': projectId } },
  )
  if (response.data.code !== 0) throw new Error(response.data.message)
  return response.data.data
}

export const cancelMission = async (runId: string, projectId: string): Promise<Record<string, unknown>> =>
  apiPost(`/missions/runs/${encodeURIComponent(runId)}/cancel`, {}, { headers: { 'X-Project-Id': projectId } })

export const retryMission = async (runId: string, projectId: string, stepId?: string): Promise<Record<string, unknown>> =>
  apiPost(`/missions/runs/${encodeURIComponent(runId)}/retry`, stepId ? { step_id: stepId } : {}, {
    headers: { 'X-Project-Id': projectId },
  })

export interface MissionAuditEvent {
  id: string
  event_type: string
  actor_id?: string | null
  task_id?: string | null
  step_run_id?: string | null
  delegation_id?: string | null
  data: Record<string, unknown>
  created_at: string
}

export const listMissionAudit = async (runId: string, projectId: string): Promise<MissionAuditEvent[]> => {
  const result = await apiGet<{ run_id: string; items: MissionAuditEvent[] }>(`/missions/runs/${encodeURIComponent(runId)}/audit`, {
    headers: { 'X-Project-Id': projectId },
  })
  return result.items
}

export const streamMissionEvents = async (
  runId: string,
  projectId: string,
  onEvent: (event: MissionEvent) => void,
  signal: AbortSignal,
  afterSequence = 0,
): Promise<void> => {
  let cursor = Math.max(0, afterSequence)
  let reconnects = 0
  const terminalEvents = new Set(['mission.completed', 'mission.failed', 'mission.cancelled'])
  while (!signal.aborted) {
    try {
      const response = await apiFetch(`${apiBaseUrl}/missions/runs/${encodeURIComponent(runId)}/events/stream?after_sequence=${cursor}`, {
        signal,
        headers: { 'X-Project-Id': projectId, 'Last-Event-ID': String(cursor) },
      })
      for await (const frame of readSse(response, { signal })) {
        if (signal.aborted) return
        const event = JSON.parse(frame.data) as MissionEvent
        cursor = Math.max(cursor, event.sequence)
        onEvent(event)
        if (terminalEvents.has(frame.event)) return
      }
      if (signal.aborted) return
      if (reconnects >= 3) throw new Error('Mission SSE 连接意外结束，已达到最大重连次数')
      await new Promise<void>((resolve) => window.setTimeout(resolve, 300 * 2 ** reconnects++))
    } catch (reason: unknown) {
      if (signal.aborted) return
      if (reconnects >= 3) throw reason
      await new Promise<void>((resolve) => window.setTimeout(resolve, 300 * 2 ** reconnects++))
    }
  }
}
