// @vitest-environment jsdom

import { beforeEach, describe, expect, it, vi } from 'vitest'

const apiClientGetMock = vi.hoisted(() => vi.fn())
const apiFetchMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/client', () => ({
  apiBaseUrl: '/api/v1',
  apiClient: { get: apiClientGetMock },
  apiFetch: apiFetchMock,
  apiMode: 'api',
  apiRequestHeaders: (headers: Record<string, string>) => headers,
  assertApiRuntimeConfig: vi.fn(),
}))

import { reportTransportProvider } from './report-transport'

describe('reportTransportProvider', () => {
  beforeEach(() => {
    apiClientGetMock.mockReset()
    apiFetchMock.mockReset()
  })

  it('downloads an artifact and derives the UTF-8 filename', async () => {
    const click = vi.fn()
    vi.spyOn(document, 'createElement').mockReturnValue({
      click,
      set href(_value: string) {},
      set download(_value: string) {},
    } as unknown as HTMLAnchorElement)
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:report')
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
    apiClientGetMock.mockResolvedValueOnce({
      data: new Blob(['report']),
      headers: { 'content-disposition': "attachment; filename*=UTF-8''地质报告.docx" },
    })

    const filename = await reportTransportProvider.downloadArtifact('run-1', 'artifact-1')

    expect(filename).toBe('地质报告.docx')
    expect(apiClientGetMock).toHaveBeenCalledWith('/api/v1/reports/runs/run-1/artifacts/artifact-1/download', { responseType: 'blob' })
    expect(click).toHaveBeenCalledOnce()
  })

  it('replays terminal SSE events and advances the event cursor', async () => {
    const payload = [
      'event: report.completed',
      'data: {"report_run_id":"run-2","sequence":9,"event_type":"report.completed","data_json":{"status":"completed"},"created_at":"2026-09-26T14:00:00Z"}',
      '',
      '',
    ].join('\n')
    apiFetchMock.mockResolvedValueOnce({
      body: new ReadableStream({
        start(controller) {
          controller.enqueue(new TextEncoder().encode(payload))
          controller.close()
        },
      }),
    })
    const onEvent = vi.fn()

    const stream = reportTransportProvider.openEventStream('run-2', 8, onEvent)
    await vi.waitFor(() => expect(onEvent).toHaveBeenCalledOnce())
    stream.close()

    expect(apiFetchMock).toHaveBeenCalledWith('/api/v1/reports/runs/run-2/events/stream?after_sequence=8', {
      headers: { Accept: 'text/event-stream', 'Last-Event-ID': '8' },
      signal: expect.any(AbortSignal),
    })
    expect(onEvent).toHaveBeenCalledWith(expect.objectContaining({ runId: 'run-2', sequence: 9, eventType: 'report.completed' }))
  })
})
