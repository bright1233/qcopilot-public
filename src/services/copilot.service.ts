import type { CopilotEvent, CopilotMessage, CopilotMode, ConversationSummary, Task } from '@/types'
import { ApiRequestError, apiBaseUrl, apiFetch, apiRequestHeaders, assertApiRuntimeConfig, assertProjectContext } from '@/api/client'
import { copilotProvider } from '@/bootstrap/providers'
import { messageId, now, sleep } from './copilot.helpers'
import { apiTask, mapApiEvent } from './copilot.events'
export { sendCopilotMock, streamCopilotMock } from './copilot.mock'
export { apiQueryMessage, streamCopilotApi, streamCopilotResumeApi } from './copilot.events'

const normalizeConversationMode = (value: unknown): CopilotMode => {
  const mode = String(value ?? '').toLowerCase()
  if (mode === 'query' || mode === 'data_query') return 'query'
  if (mode === 'rag' || mode === 'knowledge_rag') return 'rag'
  if (mode === 'workflow') return 'workflow'
  if (mode === 'report') return 'report'
  return 'chat'
}

type ApiEnvelope<T> = { data: T }

type ApiContract = {
  version: string
  conversationSnapshot: boolean
}

let apiContractPromise: Promise<ApiContract> | null = null

const isRetryableApiError = (error: unknown): boolean => {
  if (!(error instanceof ApiRequestError)) return true
  return error.status === 408 || error.status === 425 || error.status === 429 || Boolean(error.status && error.status >= 500)
}

const retryDelay = (attempt: number): number => 300 * 2 ** attempt

const waitForRetry = async (attempt: number, signal?: AbortSignal): Promise<void> => {
  const shouldContinue = await sleep(retryDelay(attempt), signal)
  if (!shouldContinue) throw new DOMException('The operation was aborted.', 'AbortError')
}

const fetchApiJson = async <T>(path: string, signal?: AbortSignal): Promise<T> => {
  assertApiRuntimeConfig()
  for (let attempt = 0; ; attempt += 1) {
    try {
      const response = await apiFetch(`${apiBaseUrl}${path}`, { headers: apiRequestHeaders(), signal })
      const envelope = (await response.json()) as ApiEnvelope<T>
      return envelope.data
    } catch (error) {
      if (attempt >= 2 || !isRetryableApiError(error)) throw error
      await waitForRetry(attempt, signal)
    }
  }
}

const getApiContract = async (signal?: AbortSignal): Promise<ApiContract> => {
  if (!apiContractPromise) {
    apiContractPromise = fetchApiJson<Record<string, unknown>>('/runtime-contract', signal)
      .then((value) => ({
        version: String(value.version ?? 'legacy'),
        conversationSnapshot: value.conversation_snapshot === true,
      }))
      .catch((error) => {
        // Older running backends do not expose the contract endpoint. They
        // remain usable through the legacy conversation fallback.
        if (error instanceof ApiRequestError && error.status === 404) return { version: 'legacy', conversationSnapshot: false }
        apiContractPromise = null
        throw error
      })
  }
  return apiContractPromise
}

type ConversationSnapshot = {
  conversation: Record<string, unknown>
  messages: Array<Record<string, unknown>>
  active_task?: Record<string, unknown> | null
  events: Array<Record<string, unknown>>
}

const restoreLegacyConversation = async (conversationId: string, signal?: AbortSignal): Promise<ConversationSnapshot> => {
  const legacyConversation = await fetchApiJson<Record<string, unknown>>(`/conversations/${encodeURIComponent(conversationId)}`, signal)
  const legacyMessages = await fetchApiJson<{ items: Array<Record<string, unknown>> }>(
    `/conversations/${encodeURIComponent(conversationId)}/messages`,
    signal,
  )
  const legacyTask = legacyConversation.last_task as Record<string, unknown> | null | undefined
  let taskEvents: Array<Record<string, unknown>> = []
  if (legacyTask?.id) {
    try {
      const legacyEventData = await fetchApiJson<{ items: Array<Record<string, unknown>> }>(
        `/tasks/${encodeURIComponent(String(legacyTask.id))}/events?after_sequence=0`,
        signal,
      )
      taskEvents = legacyEventData.items.map((item) => ({ ...item, task_id: legacyTask.id }))
    } catch (error) {
      // Older runtimes may not persist task events. Messages can still be restored.
      if (!(error instanceof ApiRequestError && error.status === 404)) throw error
    }
  }
  return {
    conversation: legacyConversation,
    messages: legacyMessages.items,
    active_task: legacyTask,
    events: taskEvents,
  }
}

const mutateApiJson = async <T>(
  path: string,
  method: 'PATCH' | 'POST' | 'DELETE',
  body?: Record<string, unknown>,
  signal?: AbortSignal,
): Promise<T> => {
  assertApiRuntimeConfig()
  const response = await apiFetch(`${apiBaseUrl}${path}`, {
    method,
    headers: apiRequestHeaders({ 'Content-Type': 'application/json' }),
    body: body ? JSON.stringify(body) : undefined,
    signal,
  })
  const envelope = (await response.json()) as ApiEnvelope<T>
  return envelope.data
}

const apiConversation = (value: Record<string, unknown>): ConversationSummary => ({
  id: String(value.id ?? ''),
  projectId: String(value.project_id ?? ''),
  title: String(value.title ?? '新对话'),
  mode: normalizeConversationMode(value.mode),
  status: value.status === 'archived' ? 'archived' : 'active',
  createdAt: String(value.created_at ?? now()),
  updatedAt: String(value.updated_at ?? now()),
  lastMessageAt: value.last_message_at ? String(value.last_message_at) : null,
  messageCount: Number(value.message_count ?? 0),
  taskCount: Number(value.task_count ?? 0),
  pinned: Boolean(value.pinned),
  titleSource: value.title_source === 'manual' || value.title_source === 'auto' ? value.title_source : 'initial',
  titleStatus:
    value.title_status === 'generating' ||
    value.title_status === 'generated' ||
    value.title_status === 'manual' ||
    value.title_status === 'failed'
      ? value.title_status
      : 'pending',
})

export async function listConversationsApi(
  projectId: string,
  keyword?: string,
  includeArchived = false,
  signal?: AbortSignal,
): Promise<ConversationSummary[]> {
  const query = new URLSearchParams()
  if (keyword?.trim()) query.set('keyword', keyword.trim())
  if (includeArchived) query.set('include_archived', 'true')
  const suffix = query.toString() ? `?${query.toString()}` : ''
  const data = await fetchApiJson<{ items: Array<Record<string, unknown>> }>(
    `/projects/${encodeURIComponent(projectId)}/conversations${suffix}`,
    signal,
  )
  return data.items.map(apiConversation)
}

export async function updateConversationApi(
  conversationId: string,
  changes: { title?: string; status?: 'active' | 'archived'; pinned?: boolean },
  signal?: AbortSignal,
): Promise<ConversationSummary> {
  const data = await mutateApiJson<Record<string, unknown>>(
    `/conversations/${encodeURIComponent(conversationId)}`,
    'PATCH',
    changes,
    signal,
  )
  return apiConversation(data)
}

const restoredMessage = (value: Record<string, unknown>): CopilotMessage => {
  const rawType = String(value.message_type ?? 'text')
  const allowed: CopilotMessage['type'][] = [
    'text',
    'status',
    'query_result',
    'layer_result',
    'rag_answer',
    'citation',
    'workflow_plan',
    'workflow_execution',
    'report_task',
    'mcp_tool',
    'confirmation',
    'response',
    'error',
  ]
  const type = allowed.includes(rawType as CopilotMessage['type']) ? (rawType as CopilotMessage['type']) : 'text'
  const taskId = value.task_id ? String(value.task_id) : undefined
  const stableAssistantId = value.role !== 'user' && type === 'text' && taskId ? taskId : ''
  return {
    id: stableAssistantId || String(value.id ?? messageId()),
    role: value.role === 'user' ? 'user' : 'assistant',
    type,
    content: value.content ? String(value.content) : undefined,
    payload: value.payload_json as CopilotMessage['payload'],
    createdAt: String(value.created_at ?? now()),
    taskId,
  }
}

export async function restoreCopilotApi(
  projectId: string,
  conversationId?: string,
  signal?: AbortSignal,
): Promise<{
  conversationId: string | null
  messages: CopilotMessage[]
  task: Task | null
  events: CopilotEvent[]
  conversations: ConversationSummary[]
}> {
  assertApiRuntimeConfig()
  assertProjectContext(projectId)
  const contract = await getApiContract(signal)
  let selectedConversationId = conversationId
  let conversations: ConversationSummary[] = []
  if (!selectedConversationId) {
    conversations = await listConversationsApi(projectId, undefined, false, signal)
    selectedConversationId = conversations[0]?.id
  }
  if (!selectedConversationId) {
    return {
      conversationId: selectedConversationId,
      messages: [],
      task: null,
      events: [],
      conversations,
    }
  }
  let snapshot: ConversationSnapshot
  if (contract.conversationSnapshot) {
    try {
      snapshot = await fetchApiJson<ConversationSnapshot>(`/conversations/${encodeURIComponent(selectedConversationId)}/snapshot`, signal)
    } catch (error) {
      // A mixed deployment can advertise the new contract before every
      // worker/router has reloaded. Keep the session usable during rollout.
      if (!(error instanceof ApiRequestError && error.status === 404)) throw error
      snapshot = await restoreLegacyConversation(selectedConversationId, signal)
    }
  } else {
    snapshot = await restoreLegacyConversation(selectedConversationId, signal)
  }
  const task = snapshot.active_task ? apiTask(snapshot.active_task) : null
  const events = snapshot.events.map((item) =>
    mapApiEvent(
      String(item.event_type) as CopilotEvent['type'],
      (item.data_json ?? {}) as Record<string, unknown>,
      String(item.task_id ?? task?.id ?? ''),
      selectedConversationId,
      Number(item.sequence ?? 0),
      String(item.event_id ?? `${String(item.task_id ?? task?.id ?? '')}:${Number(item.sequence ?? 0)}`),
    ),
  )
  return {
    conversationId: selectedConversationId,
    messages: snapshot.messages.map(restoredMessage),
    task,
    events,
    conversations,
  }
}

export async function restoreTaskApi(taskId: string, signal?: AbortSignal): Promise<{ task: Task; events: CopilotEvent[] }> {
  const task = apiTask(await fetchApiJson<Record<string, unknown>>(`/tasks/${taskId}`, signal))
  const eventData = await fetchApiJson<{ items: Array<Record<string, unknown>> }>(`/tasks/${taskId}/events?after_sequence=0`, signal)
  return {
    task,
    events: eventData.items.map((item) =>
      mapApiEvent(
        String(item.event_type) as CopilotEvent['type'],
        (item.data_json ?? {}) as Record<string, unknown>,
        taskId,
        task.conversationId,
        Number(item.sequence ?? 0),
      ),
    ),
  }
}

export const streamCopilot = (
  mode: CopilotMode,
  message: string,
  projectId: string,
  signal?: AbortSignal,
  conversationId?: string,
  selectedLayerIds: string[] = [],
): AsyncGenerator<CopilotEvent> => copilotProvider.stream(mode, message, projectId, signal, conversationId, selectedLayerIds)

export const streamCopilotResume = (
  taskId: string,
  approved: boolean,
  projectId: string,
  signal?: AbortSignal,
): AsyncGenerator<CopilotEvent> => copilotProvider.resume(taskId, approved, projectId, signal)
