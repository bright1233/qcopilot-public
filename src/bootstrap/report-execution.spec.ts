import { beforeEach, describe, expect, it, vi } from 'vitest'

const apiGetMock = vi.hoisted(() => vi.fn())
const apiPostMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/client', () => ({ apiGet: apiGetMock, apiPost: apiPostMock, apiMode: 'api' }))

import { reportExecutionProvider } from './report-execution'

describe('reportExecutionProvider', () => {
  beforeEach(() => {
    apiGetMock.mockReset()
    apiPostMock.mockReset()
  })

  it('plans and starts a report through the execution contract', async () => {
    apiPostMock.mockResolvedValueOnce({ planId: 'plan-1', sections: [], generationOrder: [], missingRequirements: [] })
    await reportExecutionProvider.plan({ reportType: 'geology', templateId: 'tpl-1', projectId: 'p-1', userRequest: '生成报告' })
    expect(apiPostMock).toHaveBeenCalledWith('/reports/plan', expect.objectContaining({ templateId: 'tpl-1', projectId: 'p-1' }))

    apiPostMock.mockResolvedValueOnce({ runId: 'run-1', status: 'queued' })
    await reportExecutionProvider.generate({ planId: 'plan-1', projectId: 'p-1' })
    expect(apiPostMock).toHaveBeenCalledWith('/reports/generate', { planId: 'plan-1', projectId: 'p-1' })
  })

  it('routes section recovery and export actions to stable paths', async () => {
    apiPostMock.mockResolvedValue({ runId: 'run-1', status: 'queued', readySections: [] })
    await reportExecutionProvider.regenerateSection('run-1', 'summary')
    await reportExecutionProvider.overrideSection('run-1', 'summary', '人工修订')
    await reportExecutionProvider.export('run-1', 'pdf')
    expect(apiPostMock).toHaveBeenNthCalledWith(1, '/reports/runs/run-1/sections/summary/regenerate', {})
    expect(apiPostMock).toHaveBeenNthCalledWith(2, '/reports/runs/run-1/sections/summary/override', { content: '人工修订' })
    expect(apiPostMock).toHaveBeenNthCalledWith(3, '/reports/runs/run-1/export', { format: 'pdf' })
  })

  it('maps persisted report events for cursor-based replay', async () => {
    apiGetMock.mockResolvedValueOnce({
      run_id: 'run-2',
      items: [
        {
          id: 'evt-1',
          report_run_id: 'run-2',
          sequence: 7,
          event_type: 'report.section.completed',
          data_json: { section_key: 'summary' },
          created_at: '2026-09-26T13:00:00Z',
        },
      ],
    })

    const events = await reportExecutionProvider.getEvents('run-2', 6)

    expect(apiGetMock).toHaveBeenCalledWith('/reports/runs/run-2/events', { params: { after_sequence: 6 } })
    expect(events[0]).toMatchObject({ id: 'evt-1', runId: 'run-2', sequence: 7, eventType: 'report.section.completed' })
  })
})
