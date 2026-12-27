import { describe, expect, it, vi } from 'vitest'

const apiGetMock = vi.hoisted(() => vi.fn())
const apiPostMock = vi.hoisted(() => vi.fn())
const apiPatchMock = vi.hoisted(() => vi.fn())
const apiDeleteMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/client', () => ({
  apiDelete: apiDeleteMock,
  apiGet: apiGetMock,
  apiMode: 'api',
  apiPatch: apiPatchMock,
  apiPost: apiPostMock,
}))

import { dataSourceProvider } from './data-source'

describe('dataSourceProvider', () => {
  it('routes data-source and schema operations through the API contract', async () => {
    apiGetMock
      .mockResolvedValueOnce([{ id: 'source-1', name: '地矿库', type: 'postgresql' }])
      .mockResolvedValueOnce({ data_source_id: 'source-1', schema_version: 'v1', tables: [] })
    apiPostMock
      .mockResolvedValueOnce({ id: 'source-2', name: 'PostGIS', read_only: true })
      .mockResolvedValueOnce({ data_source_id: 'source-1', status: 'healthy', checked_at: '2026-09-26T12:00:00Z' })
      .mockResolvedValueOnce({
        data_source_id: 'source-1',
        mode: 'full',
        schema_version: 'v2',
        table_count: 1,
        column_count: 2,
        refreshed_at: '2026-09-26T12:00:00Z',
      })
    apiPatchMock.mockResolvedValueOnce({ id: 'source-2', name: 'PostGIS 新', read_only: true })
    apiDeleteMock.mockResolvedValueOnce({ id: 'source-2', deleted: true })

    const list = await dataSourceProvider.list('project-a')
    const created = await dataSourceProvider.create({
      name: 'PostGIS',
      type: 'postgresql',
      connection_ref: 'secret',
      project_scope: ['project-a'],
    })
    const updated = await dataSourceProvider.update('source-2', { name: 'PostGIS 新' })
    await dataSourceProvider.remove('source-2')
    const connection = await dataSourceProvider.testConnection('source-1')
    const schema = await dataSourceProvider.schema('source-1')
    const refreshed = await dataSourceProvider.refreshSchema('source-1', { mode: 'full' })

    expect(apiGetMock).toHaveBeenNthCalledWith(1, '/data-sources', { params: { project_id: 'project-a' } })
    expect(apiPostMock).toHaveBeenNthCalledWith(1, '/data-sources', expect.objectContaining({ read_only: true }))
    expect(apiPatchMock).toHaveBeenCalledWith('/data-sources/source-2', { name: 'PostGIS 新' })
    expect(apiDeleteMock).toHaveBeenCalledWith('/data-sources/source-2')
    expect(apiPostMock).toHaveBeenNthCalledWith(2, '/data-sources/source-1/connection-test', {})
    expect(apiGetMock).toHaveBeenNthCalledWith(2, '/data-sources/source-1/schema')
    expect(apiPostMock).toHaveBeenNthCalledWith(3, '/data-sources/source-1/schema/refresh', { mode: 'full', schema_name: undefined })
    expect(list[0].id).toBe('source-1')
    expect(created.id).toBe('source-2')
    expect(updated.name).toBe('PostGIS 新')
    expect(connection.status).toBe('healthy')
    expect(schema.schema_version).toBe('v1')
    expect(refreshed.schema_version).toBe('v2')
  })
})
