import { describe, expect, it, vi } from 'vitest'

const apiGetMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/client', () => ({ apiGet: apiGetMock, apiMode: 'api' }))

import { reportCatalogProvider } from './report-catalog'

describe('reportCatalogProvider', () => {
  it('maps templates and report tasks through the API contract', async () => {
    apiGetMock
      .mockResolvedValueOnce({
        items: [
          {
            id: 'tpl-1',
            name: '区域报告',
            type: '区域调查',
            chapters: 8,
            updated_at: '2026-09-26T12:00:00Z',
            creator: 'admin',
            status: '已发布',
            color: '#4f8df7',
            project_id: 'project-a',
          },
        ],
      })
      .mockResolvedValueOnce({
        items: [
          {
            id: 'report-1',
            report_id: 'report-1',
            run_id: 'run-1',
            name: '阶段报告',
            template: '区域报告',
            status: '进行中',
            progress: 50,
            created_at: '2026-09-26T12:00:00Z',
            project: 'project-a',
          },
        ],
      })

    const templates = await reportCatalogProvider.templates('project-a')
    const tasks = await reportCatalogProvider.tasks('project-a')

    expect(apiGetMock).toHaveBeenNthCalledWith(1, '/reports/templates', { params: { project_id: 'project-a' } })
    expect(apiGetMock).toHaveBeenNthCalledWith(2, '/reports', { params: { project_id: 'project-a' } })
    expect(templates[0]).toMatchObject({ id: 'tpl-1', updatedAt: '2026-09-26' })
    expect(tasks[0]).toMatchObject({ id: 'run-1', reportId: 'report-1', runId: 'run-1', progress: 50 })
  })
})
