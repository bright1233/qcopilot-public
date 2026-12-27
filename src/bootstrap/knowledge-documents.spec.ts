// @vitest-environment jsdom

import { beforeEach, describe, expect, it, vi } from 'vitest'

const apiGetMock = vi.hoisted(() => vi.fn())
const apiPostMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/client', () => ({ apiGet: apiGetMock, apiPost: apiPostMock, apiMode: 'api' }))

import { KNOWLEDGE_INGEST_TIMEOUT_MS, knowledgeDocumentProvider } from './knowledge-documents'

describe('knowledgeDocumentProvider', () => {
  beforeEach(() => {
    apiGetMock.mockReset()
    apiPostMock.mockReset()
  })

  it('uploads a document with base64 content and the long ingestion timeout', async () => {
    apiPostMock.mockResolvedValueOnce({ document_id: 'doc-1', knowledge_base_id: 'kb-1', status: 'queued' })
    await knowledgeDocumentProvider.uploadDocument('kb-1', new File(['geology'], 'report.pdf', { type: 'application/pdf' }), {
      reviewBeforeIndex: true,
      asyncIngest: true,
    })

    expect(apiPostMock).toHaveBeenCalledWith(
      '/knowledge/kb-1/documents?async=true',
      expect.objectContaining({ file_name: 'report.pdf', content_base64: 'Z2VvbG9neQ==', review_before_index: true }),
      { timeout: KNOWLEDGE_INGEST_TIMEOUT_MS },
    )
  })

  it('builds the knowledge base through the async pipeline contract', async () => {
    apiPostMock.mockResolvedValueOnce({ status: 'queued', results: [] })
    await knowledgeDocumentProvider.build('kb-2', { reviewBeforeIndex: true, asyncIngest: true })

    expect(apiPostMock).toHaveBeenCalledWith('/knowledge/kb-2/build?async=true', {
      document_ids: [],
      duplicate_policy: 'skip',
      review_before_index: true,
    })
  })

  it('maps the latest pipeline run to ordered UI stages', async () => {
    apiGetMock.mockResolvedValueOnce({
      items: [
        {
          id: 'run-1',
          status: 'running',
          current_stage: 'embedding',
          progress: 0.6,
          metrics: { chunk_count: 42 },
        },
      ],
    })

    const stages = await knowledgeDocumentProvider.pipeline('kb-3')

    expect(apiGetMock).toHaveBeenCalledWith('/knowledge/kb-3/pipeline-runs')
    expect(stages).toHaveLength(9)
    expect(stages[0]).toMatchObject({ id: 'source', status: 'completed', count: '42' })
    expect(stages[6]).toMatchObject({ id: 'embedding', status: 'running', count: '42' })
  })
})
