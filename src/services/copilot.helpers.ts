import type { CopilotMessage } from '@/types'

export const now = (): string => new Date().toISOString()
export const messageId = (): string => `msg_${Date.now()}_${Math.random().toString(16).slice(2)}`

export const sleep = (milliseconds: number, signal?: AbortSignal): Promise<boolean> =>
  new Promise((resolve) => {
    if (signal?.aborted) {
      resolve(false)
      return
    }
    const timer = window.setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve(true)
    }, milliseconds)
    const onAbort = (): void => {
      window.clearTimeout(timer)
      resolve(false)
    }
    signal?.addEventListener('abort', onAbort, { once: true })
  })

export const makeMessage = (type: CopilotMessage['type'], content: string, payload?: CopilotMessage['payload']): CopilotMessage => ({
  id: messageId(),
  role: 'assistant',
  type,
  content,
  payload,
  createdAt: now(),
})
