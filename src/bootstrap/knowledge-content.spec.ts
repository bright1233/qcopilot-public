import { beforeEach, describe, expect, it, vi } from 'vitest'

const apiDeleteMock = vi.hoisted(() => vi.fn())
const apiGetMock = vi.hoisted(() => vi.fn())
const apiPatchMock = vi.hoisted(() => vi.fn())
const apiPostMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/client', () => ({
  apiDelete: apiDeleteMock,
  apiGet: apiGetMock,
  apiMode: 'api',
  apiPatch: apiPatchMock,
  apiPost: apiPostMock,
}))

import { knowledgeContentProvider } from './knowledge-content'

describe('knowledgeContentProvider', () => {
  beforeEach(() => {
    apiDeleteMock.mockReset()
    apiGetMock.mockReset()
    apiPatchMock.mockReset()
    apiPostMock.mockReset()
  })

  it('maps chunks and preserves the embedding status contract', async () => {
    apiGetMock.mockResolvedValueOnce({
      items: [
        {
          id: 'chunk-1',
          document_id: 'doc-1',
          content: '断裂控矿',
          token_count: 4,
          embedding_status: 'ready',
          parent_chunk_id: null,
          position: 2,
          enabled: true,
          hit_count: 3,
        },
      ],
      total: 1,
      page: 1,
      page_size: 100,
    })

    const chunks = await knowledgeContentProvider.chunks('kb-1')

    expect(apiGetMock).toHaveBeenCalledWith('/knowledge/kb-1/chunks')
    expect(chunks[0]).toMatchObject({ id: 'chunk-1', document: 'doc-1', status: '已向量化', tokens: 4, hitCount: 3 })
  })

  it('loads all segment pages with bounded pagination', async () => {
    apiGetMock.mockResolvedValueOnce({ items: [{ id: 'seg-1' }], total: 2 }).mockResolvedValueOnce({ items: [{ id: 'seg-2' }], total: 2 })

    const segments = await knowledgeContentProvider.segments('kb-1', 'doc-1')

    expect(apiGetMock).toHaveBeenNthCalledWith(1, '/datasets/kb-1/documents/doc-1/segments', { params: { page: 1, page_size: 100 } })
    expect(apiGetMock).toHaveBeenNthCalledWith(2, '/datasets/kb-1/documents/doc-1/segments', { params: { page: 2, page_size: 100 } })
    expect(segments.map((item) => item.id)).toEqual(['seg-1', 'seg-2'])
  })

  it('routes segment edits and document lifecycle actions', async () => {
    apiPatchMock.mockResolvedValueOnce({ id: 'seg-1', content: '更新后的内容' })
    await knowledgeContentProvider.updateSegment('kb-1', 'doc-1', 'seg-1', { content: '更新后的内容' })
    await knowledgeContentProvider.pauseDocument('kb-1', 'doc-1')
    await knowledgeContentProvider.reindexDocument('kb-1', 'doc-1', { asyncIngest: true })

    expect(apiPatchMock).toHaveBeenCalledWith('/datasets/kb-1/documents/doc-1/segments/seg-1', { content: '更新后的内容' })
    expect(apiPostMock).toHaveBeenNthCalledWith(1, '/datasets/kb-1/documents/doc-1/pause', {})
    expect(apiPostMock).toHaveBeenNthCalledWith(2, '/datasets/kb-1/documents/doc-1/reindex?async=true', {})
  })

  it('maps metadata and member contracts to domain calls', async () => {
    apiGetMock
      .mockResolvedValueOnce({
        items: [
          { id: 'meta-1', knowledge_base_id: 'kb-1', name: '矿种', field_type: 'string', description: '', built_in: false, enabled: true },
        ],
      })
      .mockResolvedValueOnce({ items: [{ id: 'member-1', knowledge_base_id: 'kb-1', user_id: 'u-1', role: 'editor' }] })
    await knowledgeContentProvider.metadataFields('kb-1')
    await knowledgeContentProvider.members('kb-1')
    await knowledgeContentProvider.createTag('kb-1', '重点矿区')

    expect(apiGetMock).toHaveBeenNthCalledWith(1, '/datasets/kb-1/metadata')
    expect(apiGetMock).toHaveBeenNthCalledWith(2, '/datasets/kb-1/members')
    expect(apiPostMock).toHaveBeenCalledWith('/datasets/kb-1/tags', { name: '重点矿区' })
  })
})
