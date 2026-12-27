import type { CopilotEvent, CopilotMode } from '@/types'
import { apiMode } from '@/api/client'
import { streamCopilotApi, streamCopilotResumeApi } from '@/services/copilot.events'
import { streamCopilotMock } from '@/services/copilot.mock'
import { now } from '@/services/copilot.helpers'

export type CopilotStreamProvider = {
  stream: (
    mode: CopilotMode,
    message: string,
    projectId: string,
    signal?: AbortSignal,
    conversationId?: string,
    selectedLayerIds?: string[],
  ) => AsyncGenerator<CopilotEvent>
  resume: (taskId: string, approved: boolean, projectId: string, signal?: AbortSignal) => AsyncGenerator<CopilotEvent>
}

const mockResume = async function* (): AsyncGenerator<CopilotEvent> {
  yield {
    type: 'task.error',
    data: {
      message: {
        id: `error_${Date.now()}`,
        role: 'assistant',
        type: 'error',
        content: '当前 Mock 模式不支持恢复任务。',
        createdAt: now(),
      },
    },
  }
}

const apiProvider: CopilotStreamProvider = {
  stream: streamCopilotApi,
  resume: streamCopilotResumeApi,
}

const mockProvider: CopilotStreamProvider = {
  stream: (mode, message, projectId, signal) => streamCopilotMock(mode, message, projectId, signal),
  resume: mockResume,
}

/**
 * Runtime mode is selected once at the composition root. Domain services only
 * depend on this provider and must not branch on VITE_API_MODE per request.
 */
export const copilotProvider: CopilotStreamProvider = apiMode === 'api' ? apiProvider : mockProvider
