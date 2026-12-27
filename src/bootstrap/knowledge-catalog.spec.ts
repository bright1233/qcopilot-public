import { describe, expect, it, vi } from 'vitest'

const apiGetMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/client', () => ({ apiGet: apiGetMock, apiMode: 'api' }))

import { knowledgeCatalogProvider } from './knowledge-catalog'

describe('knowledgeCatalogProvider', () => {
  it('maps API knowledge bases and forwards search/project filters', async () => {
    apiGetMock.mockResolvedValueOnce({
      items: [
        {
          id: 'kb-1',
          name: '地质资料库',
          description: '测试知识库',
          documents: 3,
          chunks: 10,
          embedding_model: 'text-embedding-v4',
          updated_at: '2026-09-26T12:00:00Z',
          status: 'published',
          storage: '1 GB',
          provider: 'internal',
        },
      ],
    })

    const bases = await knowledgeCatalogProvider.datasets('project-a', '地质')

    expect(apiGetMock).toHaveBeenCalledWith('/datasets', { params: { project_id: 'project-a', search: '地质' } })
    expect(bases[0]).toMatchObject({ id: 'kb-1', status: '已发布', embeddingModel: 'text-embedding-v4' })
  })
})
