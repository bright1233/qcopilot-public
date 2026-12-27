import { describe, expect, it, vi } from 'vitest'

const apiGetMock = vi.hoisted(() => vi.fn())
const apiPostMock = vi.hoisted(() => vi.fn())
const apiPatchMock = vi.hoisted(() => vi.fn())
const apiDeleteMock = vi.hoisted(() => vi.fn())
const apiUploadMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/client', () => ({
  apiDelete: apiDeleteMock,
  apiGet: apiGetMock,
  apiMode: 'api',
  apiPatch: apiPatchMock,
  apiPost: apiPostMock,
  apiUpload: apiUploadMock,
}))

import { dataCatalogProvider } from './data-catalog'

describe('dataCatalogProvider', () => {
  it('maps API assets and forwards the project filter', async () => {
    apiGetMock.mockResolvedValueOnce({
      items: [
        {
          id: 'asset-1',
          name: '区域边界',
          type: 'vector',
          source: 'PostGIS',
          project: '项目 A',
          project_id: 'project-a',
          crs: 'EPSG:4326',
          updated_at: '2026-09-26T12:00:00Z',
          owner: 'admin',
          status: 'published',
          tags: ['边界'],
          size: '1 MB',
          is_demo: false,
        },
      ],
    })

    const assets = await dataCatalogProvider.list('project-a')

    expect(apiGetMock).toHaveBeenCalledWith('/data', { params: { project_id: 'project-a' } })
    expect(assets[0]).toMatchObject({ id: 'asset-1', type: '矢量图层', status: '已发布', projectId: 'project-a' })
  })

  it('routes asset mutations and preview through the provider contract', async () => {
    const apiAsset = {
      id: 'asset-2',
      name: '矿点',
      type: 'vector',
      source: 'upload',
      project: '项目 A',
      project_id: 'project-a',
      crs: 'EPSG:4326',
      updated_at: '2026-09-26T12:00:00Z',
      owner: 'admin',
      status: 'uploaded',
      tags: [],
      size: '2 MB',
    }
    apiPostMock.mockResolvedValueOnce(apiAsset)
    apiPatchMock.mockResolvedValueOnce({ ...apiAsset, status: 'published' })
    apiDeleteMock.mockResolvedValueOnce({ id: 'asset-2', deleted: true })
    apiUploadMock.mockResolvedValueOnce({ ...apiAsset, name: '矿点.zip' })
    apiGetMock.mockResolvedValueOnce({ available: true, kind: 'table', columns: ['name'], rows: [['矿点']], size_bytes: 10 })

    const created = await dataCatalogProvider.create({
      name: '矿点',
      type: '矢量图层',
      source: 'upload',
      project_id: 'project-a',
      crs: 'EPSG:4326',
      tags: [],
    })
    const updated = await dataCatalogProvider.update('asset-2', { status: '已发布' })
    await dataCatalogProvider.remove('asset-2')
    const uploaded = await dataCatalogProvider.upload('asset-2', new File(['x'], 'asset.zip'))
    const preview = await dataCatalogProvider.preview('asset-2')

    expect(apiPostMock).toHaveBeenCalledWith('/data', expect.objectContaining({ type: 'vector', project_id: 'project-a' }))
    expect(apiPatchMock).toHaveBeenCalledWith('/data/asset-2', expect.objectContaining({ status: 'published' }))
    expect(apiDeleteMock).toHaveBeenCalledWith('/data/asset-2')
    expect(apiUploadMock).toHaveBeenCalledWith('/data/asset-2/upload', expect.any(File))
    expect(apiGetMock).toHaveBeenLastCalledWith('/data/asset-2/preview')
    expect(created.status).toBe('已上传')
    expect(updated.status).toBe('已发布')
    expect(uploaded.name).toBe('矿点.zip')
    expect(preview.available).toBe(true)
  })
})
