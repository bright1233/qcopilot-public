import { defineStore } from 'pinia'
import {
  listConversationsApi,
  apiQueryMessage,
  restoreCopilotApi,
  restoreTaskApi,
  streamCopilot,
  streamCopilotResume,
  updateConversationApi,
} from '@/services/copilot.service'
import { executeDataQuery, planDataQuery } from '@/services/data-query.service'
import { isApiMode } from '@/api/client'
import type {
  ConfirmationPayload,
  ConversationSummary,
  CopilotEvent,
  CopilotMessage,
  CopilotMode,
  QueryResultPayload,
  Task,
  UnifiedAnswerPayload,
  UnifiedResponseSection,
} from '@/types'
import { useTaskStore } from '@/stores/task'
import { useLayerStore } from '@/stores/layer'

export const modeLabels: Record<CopilotMode, string> = {
  chat: '智能问答',
  query: '智能问数',
  rag: '知识库问答',
  workflow: '工作流规划',
  report: '报告生成',
}

const conversationLoadRequests = new Map<string, Promise<ConversationSummary[]>>()

const eventResponseTypes = new Set<CopilotEvent['type']>([
  'task.start',
  'router.result',
  'planner.result',
  'planner.validation',
  'tool.start',
  'tool.progress',
  'tool.complete',
  'tool.error',
  'message.delta',
  'message.complete',
  'query.result',
  'rag.citation',
  'rag.citation.ready',
  'workflow.generated',
  'user.confirmation.required',
  'task.waiting_user',
  'report.progress',
  'mcp.tool.complete',
  'task.complete',
  'task.timed_out',
  'task.error',
])

const normalizeResponseMode = (value: unknown, fallback: CopilotMode = 'chat'): CopilotMode => {
  const normalized = String(value ?? '').toLowerCase()
  const aliases: Record<string, CopilotMode> = {
    general_chat: 'chat',
    data_query: 'query',
    knowledge_rag: 'rag',
    rag: 'rag',
    workflow: 'workflow',
    report: 'report',
    mcp: 'chat',
    mixed: 'chat',
    chat: 'chat',
    query: 'query',
    auto: 'chat',
  }
  return aliases[normalized] ?? fallback
}

const responseSection = (taskId: string, message: CopilotMessage): UnifiedResponseSection | null => {
  const sectionTypes = new Set<UnifiedResponseSection['type']>([
    'query_result',
    'rag_answer',
    'workflow_plan',
    'workflow_execution',
    'report_task',
    'mcp_tool',
    'confirmation',
  ])
  if (sectionTypes.has(message.type as UnifiedResponseSection['type']) && message.payload) {
    return {
      id: `${taskId}:${message.id}`,
      type: message.type as Exclude<UnifiedResponseSection['type'], 'error'>,
      payload: message.payload as never,
    }
  }
  if (message.type === 'error' && message.content) {
    return { id: `${taskId}:${message.id}`, type: 'error', content: message.content }
  }
  return null
}

const restoredResponseMessages = (messages: CopilotMessage[]): CopilotMessage[] => {
  const result: CopilotMessage[] = []
  const byTask = new Map<string, CopilotMessage>()
  for (const message of messages) {
    if (message.role !== 'assistant' || !message.taskId) {
      result.push(message)
      continue
    }
    if (message.type === 'response') {
      byTask.set(message.taskId, message)
      result.push(message)
      continue
    }
    let response = byTask.get(message.taskId)
    if (!response) {
      const payload: UnifiedAnswerPayload = {
        taskId: message.taskId,
        mode: 'chat',
        status: message.type === 'error' ? 'failed' : 'completed',
        content: message.type === 'error' ? '' : (message.content ?? ''),
        progress: 100,
        sections: [],
        error: message.type === 'error' ? message.content : undefined,
      }
      response = {
        id: `response_${message.taskId}`,
        taskId: message.taskId,
        role: 'assistant',
        type: 'response',
        payload,
        createdAt: message.createdAt,
      }
      byTask.set(message.taskId, response)
      result.push(response)
    }
    const payload = response.payload as UnifiedAnswerPayload
    if (message.type === 'text' && message.content) payload.content = message.content
    const section = responseSection(message.taskId, message)
    if (section && !payload.sections.some((item) => item.id === section.id)) payload.sections.push(section)
    if (message.type === 'error') {
      payload.status = 'failed'
      payload.error = message.content
    }
  }
  return result
}

export const useCopilotStore = defineStore('copilot', {
  state: () => ({
    mode: 'chat' as CopilotMode,
    messages: [] as CopilotMessage[],
    isSending: false,
    currentTask: null as Task | null,
    conversationId: null as string | null,
    conversations: [] as ConversationSummary[],
    conversationsLoading: false,
    conversationsError: '',
    sessionLoading: false,
    projectId: '',
    abortController: null as AbortController | null,
    processedEventKeys: new Set<string>(),
    lastSequenceByTask: {} as Record<string, number>,
  }),
  actions: {
    setProject(projectId: string): void {
      this.projectId = projectId || (isApiMode() ? '' : 'project_001')
    },
    setMode(mode: CopilotMode): void {
      this.mode = mode
    },
    clearMessages(): void {
      this.messages = []
    },
    startNewConversation(): void {
      this.stopMessage()
      this.conversationId = null
      this.currentTask = null
      this.messages = []
      this.processedEventKeys.clear()
      this.lastSequenceByTask = {}
    },
    async loadConversations(projectId?: string, includeArchived = false, keyword = ''): Promise<void> {
      if (!isApiMode()) return
      const targetProjectId = projectId ?? this.projectId
      if (!targetProjectId) return
      this.conversationsLoading = true
      this.conversationsError = ''
      const requestKey = `${targetProjectId}:${includeArchived ? 'archived' : 'active'}:${keyword.trim().toLowerCase()}`
      let request = conversationLoadRequests.get(requestKey)
      if (!request) {
        request = listConversationsApi(targetProjectId, keyword, includeArchived)
        conversationLoadRequests.set(requestKey, request)
      }
      try {
        this.conversations = await request
      } catch (error) {
        this.conversationsError = error instanceof Error ? error.message : '会话历史加载失败'
      } finally {
        if (conversationLoadRequests.get(requestKey) === request) conversationLoadRequests.delete(requestKey)
        this.conversationsLoading = false
      }
    },
    async selectConversation(conversationId: string, force = false): Promise<void> {
      if (!conversationId || (!force && conversationId === this.conversationId)) return
      await this.restoreSession(this.projectId, conversationId)
    },
    async renameConversation(conversationId: string, title: string): Promise<void> {
      if (!isApiMode()) return
      const updated = await updateConversationApi(conversationId, { title })
      const index = this.conversations.findIndex((item) => item.id === conversationId)
      if (index >= 0) this.conversations[index] = updated
    },
    async archiveConversation(conversationId: string): Promise<void> {
      if (!isApiMode()) return
      await updateConversationApi(conversationId, { status: 'archived' })
      this.conversations = this.conversations.filter((item) => item.id !== conversationId)
      if (this.conversationId === conversationId) this.startNewConversation()
    },
    async restoreConversation(conversationId: string): Promise<void> {
      if (!isApiMode()) return
      const updated = await updateConversationApi(conversationId, { status: 'active' })
      const index = this.conversations.findIndex((item) => item.id === conversationId)
      if (index >= 0) this.conversations[index] = updated
      else this.conversations = [updated, ...this.conversations]
    },
    stopMessage(): void {
      this.abortController?.abort()
    },
    handleEvent(event: CopilotEvent): void {
      const taskStore = useTaskStore()
      const layerStore = useLayerStore()
      const eventTaskId = event.data?.taskId ?? event.data?.task?.id ?? this.currentTask?.id ?? ''
      const eventSequence = event.data?.sequence
      const eventKey = event.data?.eventId ?? (eventTaskId && typeof eventSequence === 'number' ? `${eventTaskId}:${eventSequence}` : '')
      if (eventKey && this.processedEventKeys.has(eventKey)) return
      if (eventTaskId && typeof eventSequence === 'number') {
        const lastSequence = this.lastSequenceByTask[eventTaskId] ?? -1
        if (eventSequence <= lastSequence) return
        this.lastSequenceByTask[eventTaskId] = eventSequence
      }
      if (eventKey) this.processedEventKeys.add(eventKey)
      if (event.data?.conversationId) this.conversationId = event.data.conversationId
      if (event.type === 'conversation.updated' && event.data?.conversationId && event.data.conversationTitle) {
        const index = this.conversations.findIndex((item) => item.id === event.data?.conversationId)
        if (index >= 0) {
          this.conversations[index] = {
            ...this.conversations[index],
            title: event.data.conversationTitle,
            updatedAt: event.data.conversationUpdatedAt ?? this.conversations[index].updatedAt,
            lastMessageAt: event.data.conversationUpdatedAt ?? this.conversations[index].lastMessageAt,
            titleSource: 'auto',
            titleStatus: 'generated',
          }
        }
      }
      if (event.data?.task) {
        this.currentTask = event.data.task
        taskStore.upsert(event.data.task)
      }
      if (event.data?.taskPatch?.id) {
        taskStore.patch(event.data.taskPatch.id, event.data.taskPatch)
        if (this.currentTask?.id === event.data.taskPatch.id) this.currentTask = { ...this.currentTask, ...event.data.taskPatch }
      }
      if ((event.type === 'task.waiting_user' || event.type === 'user.confirmation.required') && this.currentTask) {
        const waitingTask: Task = { ...this.currentTask, status: 'waiting_user', message: '等待用户确认' }
        this.currentTask = waitingTask
        taskStore.upsert(waitingTask)
      }
      const isResponseEvent = Boolean(eventTaskId && eventResponseTypes.has(event.type))
      if (isResponseEvent) {
        let response = this.messages.find(
          (item) => item.type === 'response' && item.payload && 'taskId' in item.payload && item.payload.taskId === eventTaskId,
        )
        if (!response) {
          const responsePayload: UnifiedAnswerPayload = {
            taskId: eventTaskId,
            mode: normalizeResponseMode(event.data?.mode ?? event.data?.capability ?? this.currentTask?.type),
            status: 'running',
            content: '',
            progress: event.data?.progress ?? this.currentTask?.progress ?? 0,
            sections: [],
          }
          response = {
            id: `response_${eventTaskId}`,
            taskId: eventTaskId,
            role: 'assistant',
            type: 'response',
            payload: responsePayload,
            createdAt: new Date().toISOString(),
          }
          this.messages.push(response)
        }
        const payload = response.payload as UnifiedAnswerPayload
        const nextMode = normalizeResponseMode(event.data?.mode ?? event.data?.capability, payload.mode)
        payload.mode = nextMode
        if (event.data?.progress !== undefined) payload.progress = event.data.progress
        if (event.type === 'task.complete') payload.status = 'completed'
        if (event.type === 'task.timed_out') {
          payload.status = 'failed'
          payload.error = event.data?.message?.content ?? '任务执行超时，请重新提交。'
        }
        if (event.type === 'task.error') payload.status = 'failed'
        if (event.type === 'task.waiting_user' || event.type === 'user.confirmation.required') payload.status = 'waiting_user'
        if (event.type === 'router.result' || event.type === 'task.start') payload.status = 'running'
        if (event.type === 'message.delta' && event.data?.delta) payload.content += event.data.delta
        const message = event.data?.message
        if (message?.type === 'text' && message.content) {
          if (event.type === 'message.complete' || event.type === 'task.complete' || !payload.content) payload.content = message.content
        }
        if (message?.type === 'error') {
          payload.status = 'failed'
          payload.error = message.content ?? '任务执行失败，请稍后重试。'
        }
        const confirmation = event.data?.confirmation as ConfirmationPayload | undefined
        if (confirmation) {
          const section: UnifiedResponseSection = {
            id: `${eventTaskId}:confirmation`,
            type: 'confirmation',
            payload: confirmation,
          }
          const existing = payload.sections.findIndex((item) => item.id === section.id)
          if (existing >= 0) payload.sections[existing] = section
          else payload.sections.push(section)
        }
        const section = message ? responseSection(eventTaskId, message) : null
        if (section && section.type !== 'error' && message?.type !== 'status') {
          // Once workflow.generate returns a real definition, replace the
          // earlier text-only TaskPlan card instead of showing two competing
          // plans for the same task.
          if (section.type === 'workflow_plan' && section.payload.definitionStatus === 'ready') {
            payload.sections = payload.sections.filter((item) => item.type !== 'workflow_plan' || item.payload.definitionStatus === 'ready')
          }
          const existing = payload.sections.findIndex((item) => item.id === section.id)
          if (existing >= 0) payload.sections[existing] = section
          else payload.sections.push(section)
        }
        if (section?.type === 'error') {
          payload.status = 'failed'
          payload.error = section.content
        }
      }
      const isInternalToolStatus =
        ['tool.start', 'tool.progress', 'tool.complete'].includes(event.type) && event.data?.message?.type === 'status'
      if (event.data?.message && !isInternalToolStatus && !isResponseEvent) {
        const message = event.data.message
        const existing = this.messages.find((item) => item.id === message.id)
        if (existing) {
          existing.content = message.content ?? existing.content
          existing.type = message.type
          existing.payload = message.payload
        } else this.messages.push(message)
      }
      if (event.data?.resultLayer) {
        layerStore.addLayer(event.data.resultLayer)
        taskStore.upsert({
          id: `layer_task_${Date.now()}`,
          projectId: this.projectId,
          type: 'query',
          status: 'completed',
          progress: 100,
          message: `已创建结果图层 ${event.data.resultLayer.name}`,
        })
      }
    },
    async restoreSession(projectId?: string, conversationId?: string): Promise<void> {
      if (!isApiMode()) return
      const nextProjectId = projectId ?? this.projectId
      const projectChanged = this.projectId !== nextProjectId
      this.setProject(nextProjectId)
      if (projectChanged) {
        this.messages = []
        this.conversationId = null
        this.currentTask = null
      }
      this.processedEventKeys.clear()
      this.lastSequenceByTask = {}
      this.sessionLoading = true
      this.conversationsError = ''
      try {
        const snapshot = await restoreCopilotApi(this.projectId, conversationId)
        this.conversationId = snapshot.conversationId
        this.messages = restoredResponseMessages(snapshot.messages)
        this.currentTask = snapshot.task
        if (snapshot.task) useTaskStore().upsert(snapshot.task)
        const activeTaskId = snapshot.task?.id
        for (const event of snapshot.events) {
          // The snapshot already contains persisted messages. Replaying every
          // event from every historical task recreated old status/error cards
          // and made a restored conversation appear duplicated.
          if (activeTaskId && event.data?.taskId !== activeTaskId) continue
          if (['message.delta', 'message.complete', 'task.complete', 'task.error', 'conversation.updated'].includes(event.type)) continue
          this.handleEvent(event)
        }
        // A reconciler can mark a task timed_out after the SSE connection has
        // already closed. In that case there may be no terminal event in the
        // browser's local stream. Do not leave the reconstructed response in
        // its default running state when the persisted task is terminal.
        if (snapshot.task?.status === 'timed_out') {
          const response = this.messages.find(
            (item) => item.type === 'response' && item.taskId === snapshot.task?.id,
          )
          if (response?.payload && 'status' in response.payload) {
            const terminalPayload = response.payload as UnifiedAnswerPayload
            terminalPayload.status = 'failed'
            terminalPayload.error = '任务执行超时，请重新提交；GIS 请求请切换到“工作流规划”模式。'
          }
        }
        this.currentTask = snapshot.task
        if (snapshot.conversations.length) this.conversations = snapshot.conversations
      } catch (error) {
        this.conversationsError = error instanceof Error ? error.message : '会话加载失败，请稍后重试'
        throw error
      } finally {
        this.sessionLoading = false
      }
    },
    async restoreTask(taskId: string): Promise<void> {
      if (!isApiMode()) return
      try {
        const snapshot = await restoreTaskApi(taskId)
        this.currentTask = snapshot.task
        useTaskStore().upsert(snapshot.task)
        for (const event of snapshot.events) {
          if (['message.delta', 'message.complete', 'task.complete', 'task.error', 'conversation.updated'].includes(event.type)) continue
          this.handleEvent(event)
        }
      } catch {
        // The original stream error is already surfaced by sendMessage.
      }
    },
    async sendMessage(content: string): Promise<void> {
      const trimmed = content.trim()
      if (!trimmed || this.isSending) return
      if (isApiMode() && !this.projectId) {
        this.messages.push({
          id: `error_${Date.now()}`,
          role: 'assistant',
          type: 'error',
          content: 'missing_project_context：请先选择当前项目。',
          createdAt: new Date().toISOString(),
        })
        return
      }
      this.messages.push({
        id: `user_${Date.now()}`,
        role: 'user',
        type: 'text',
        content: trimmed,
        createdAt: new Date().toISOString(),
      })
      this.isSending = true
      this.abortController = new AbortController()
      let receivedEvent = false
      let receivedResponse = false
      let visibleResponse = false
      try {
        const layerStore = useLayerStore()
        // Visible layers are the current map context.  Only workflow mode
        // sends them to planning; other assistant modes keep their existing
        // query/RAG contracts and do not incur layer-resolution work.
        const selectedLayerIds = this.mode === 'workflow' ? layerStore.layers.filter((layer) => layer.visible).map((layer) => layer.id) : []
        for await (const event of streamCopilot(
          this.mode,
          trimmed,
          this.projectId,
          this.abortController.signal,
          this.conversationId ?? undefined,
          selectedLayerIds,
        )) {
          receivedEvent = true
          if (Boolean(event.data?.delta) || Boolean(event.data?.message?.content) || event.data?.message?.role === 'assistant')
            receivedResponse = true
          this.handleEvent(event)
          if (event.data?.delta || event.data?.message?.role === 'assistant') visibleResponse = true
        }
        if (!receivedEvent || !receivedResponse) throw new Error('copilot_empty_response')
      } catch (error) {
        const taskStore = useTaskStore()
        const isTimeout = error instanceof Error && error.message === 'copilot_stream_timeout'
        const isEmptyResponse = error instanceof Error && error.message === 'copilot_empty_response'
        const messageCountBeforeRestore = this.messages.length
        if (this.currentTask) {
          const failedTask: Task = {
            ...this.currentTask,
            status: 'failed',
            progress: this.currentTask.progress ?? 0,
            message: '任务执行失败',
            completedAt: new Date().toISOString(),
          }
          this.currentTask = failedTask
          taskStore.upsert(failedTask)
          await this.restoreTask(failedTask.id)
        }
        if (!visibleResponse && this.messages.length === messageCountBeforeRestore) {
          this.messages.push({
            id: `error_${Date.now()}`,
            role: 'assistant',
            type: 'error',
            content: isTimeout
              ? '模型服务响应超时，请稍后重试。'
              : isEmptyResponse
                ? '模型服务未返回有效回答，请检查模型配置或稍后重试。'
                : '任务执行失败，请稍后重试。',
            createdAt: new Date().toISOString(),
          })
        }
      } finally {
        this.isSending = false
        this.abortController = null
      }
    },
    async editQueryPlan(payload: QueryResultPayload): Promise<void> {
      if (this.isSending || !this.projectId || !payload.queryMessage || !payload.queryPlan) return
      this.isSending = true
      try {
        const request = {
          message: payload.queryMessage,
          project_id: this.projectId,
          plan_override: payload.queryPlan as Record<string, unknown>,
        }
        const prepared = await planDataQuery(request)
        const result = prepared.status === 'ready' && prepared.plan_hash ? await executeDataQuery(request, prepared.plan_hash) : prepared
        const mapped = apiQueryMessage(result as unknown as Record<string, unknown>).payload as QueryResultPayload | undefined
        if (!mapped) return
        for (const message of this.messages) {
          if (message.type !== 'response' || !message.payload) continue
          const response = message.payload as UnifiedAnswerPayload
          const index = response.sections.findIndex(
            (section) =>
              section.type === 'query_result' &&
              (section.payload.resultId === payload.resultId ||
                section.payload.planHash === payload.planHash ||
                section.payload.queryMessage === payload.queryMessage),
          )
          if (index >= 0) {
            response.sections[index] = {
              id: response.sections[index].id,
              type: 'query_result',
              payload: mapped,
            }
            break
          }
        }
      } catch (error) {
        this.messages.push({
          id: `error_${Date.now()}`,
          role: 'assistant',
          type: 'error',
          content: error instanceof Error ? error.message : '查询计划修改失败，请稍后重试。',
          createdAt: new Date().toISOString(),
        })
      } finally {
        this.isSending = false
      }
    },
    async confirmTask(approved: boolean): Promise<void> {
      const task = this.currentTask
      if (!task || this.isSending) return
      this.isSending = true
      this.abortController = new AbortController()
      try {
        for await (const event of streamCopilotResume(task.id, approved, this.projectId, this.abortController.signal))
          this.handleEvent(event)
      } catch {
        this.messages.push({
          id: `error_${Date.now()}`,
          role: 'assistant',
          type: 'error',
          content: '任务恢复失败，请稍后重试。',
          createdAt: new Date().toISOString(),
        })
      } finally {
        this.isSending = false
        this.abortController = null
      }
    },
  },
})
