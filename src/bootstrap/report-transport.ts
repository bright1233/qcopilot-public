import { apiBaseUrl, apiClient, apiFetch, apiMode, apiRequestHeaders, assertApiRuntimeConfig } from '@/api/client'
import type { ReportEvent } from '@/types'

export interface ReportEventStream {
  close: () => void
}

export interface ReportTransportProvider {
  downloadArtifact(runId: string, artifactId: string): Promise<string>
  openEventStream(
    runId: string,
    afterSequence: number,
    onEvent: (event: ReportEvent) => void,
    onError?: (error: Error) => void,
  ): ReportEventStream
}

interface ApiReportEvent {
  id?: string
  report_run_id: string
  sequence: number
  event_type: string
  data_json: Record<string, unknown>
  created_at: string
}

const mapEvent = (item: ApiReportEvent): ReportEvent => ({
  id: item.id,
  runId: item.report_run_id,
  sequence: item.sequence,
  eventType: item.event_type,
  data: item.data_json,
  createdAt: item.created_at,
})

const unsupported = (): never => {
  throw new Error('报告实时传输需要 API 模式')
}

const apiProvider: ReportTransportProvider = {
  async downloadArtifact(runId, artifactId) {
    const response = await apiClient.get<Blob>(
      `${apiBaseUrl}/reports/runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(artifactId)}/download`,
      { responseType: 'blob' },
    )
    const url = URL.createObjectURL(response.data)
    const anchor = document.createElement('a')
    anchor.href = url
    const disposition = response.headers['content-disposition'] as string | undefined
    const encodedName = disposition?.match(/filename\*=UTF-8''([^;]+)/iu)?.[1]
    const plainName = disposition?.match(/filename="?([^";]+)"?/iu)?.[1]
    const filename = encodedName ? decodeURIComponent(encodedName) : (plainName ?? `${runId}.docx`)
    anchor.download = filename
    anchor.click()
    URL.revokeObjectURL(url)
    return filename
  },
  openEventStream(runId, afterSequence, onEvent, onError) {
    assertApiRuntimeConfig()
    const controller = new AbortController()
    const eventTypes = new Set([
      'report.created',
      'report.sections.ready',
      'report.recovered',
      'report.section.waiting',
      'report.section.completed',
      'report.section.failed',
      'report.section.retrying',
      'report.paused',
      'report.resumed',
      'report.cancelled',
      'report.partial_regeneration',
      'report.completed',
      'report.heartbeat',
    ])
    const terminalEvents = new Set(['report.completed', 'report.cancelled'])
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
              `${apiBaseUrl}/reports/runs/${encodeURIComponent(runId)}/events/stream?after_sequence=${cursor}`,
              {
                headers: apiRequestHeaders({ Accept: 'text/event-stream', 'Last-Event-ID': String(cursor) }),
                signal: controller.signal,
              },
            )
            if (!response.body) throw new Error('报告事件流没有返回可读取的数据')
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
                if (!dataLine || !eventTypes.has(eventName)) continue
                const event = mapEvent(JSON.parse(dataLine.slice(6)) as ApiReportEvent)
                cursor = Math.max(cursor, event.sequence)
                onEvent(event)
                if (terminalEvents.has(eventName)) return
              }
            }
            if (controller.signal.aborted) return
            if (reconnects >= maxReconnects) throw new Error('报告事件流意外结束，已达到最大重连次数')
            await waitBeforeReconnect(reconnects++)
          } catch (error) {
            if (controller.signal.aborted) return
            if (reconnects >= maxReconnects) throw error
            await waitBeforeReconnect(reconnects++)
          }
        }
      } catch (error) {
        if (!controller.signal.aborted) onError?.(error instanceof Error ? error : new Error('报告事件流失败'))
      }
    })()
    return { close: () => controller.abort() }
  },
}

const mockProvider: ReportTransportProvider = {
  downloadArtifact: unsupported,
  openEventStream: unsupported,
}

/** Report artifact download and SSE transport are selected once during bootstrap. */
export const reportTransportProvider: ReportTransportProvider = apiMode === 'api' ? apiProvider : mockProvider
