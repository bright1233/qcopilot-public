// @vitest-environment jsdom

import { beforeEach, describe, expect, it, vi } from 'vitest'

const apiPostMock = vi.hoisted(() => vi.fn(async () => ({})))

vi.mock('@/api/client', () => ({
  apiDelete: vi.fn(),
  apiGet: vi.fn(),
  apiPatch: vi.fn(),
  apiPost: apiPostMock,
  apiMode: 'api',
  isApiMode: () => true,
}))

import { KNOWLEDGE_INGEST_TIMEOUT_MS, uploadKnowledgeDocument, uploadKnowledgeUrl } from './knowledge.service'

describe('knowledge ingestion requests', () => {
  beforeEach(() => {
    apiPostMock.mockClear()
  })

  it('uses the dedicated ingestion timeout for local documents', async () => {
    const file = new File(['geology'], 'report.pdf', { type: 'application/pdf' })

    await uploadKnowledgeDocument('kb-1', file)

    expect(apiPostMock).toHaveBeenCalledWith(
      '/knowledge/kb-1/documents',
      expect.objectContaining({
        file_name: 'report.pdf',
        mime_type: 'application/pdf',
        content_base64: 'Z2VvbG9neQ==',
      }),
      { timeout: KNOWLEDGE_INGEST_TIMEOUT_MS },
    )
    expect(KNOWLEDGE_INGEST_TIMEOUT_MS).toBe(600_000)
  })

  it('uses the dedicated ingestion timeout for web documents', async () => {
    await uploadKnowledgeUrl('kb-2', 'https://example.com/report', '公开报告')

    expect(apiPostMock).toHaveBeenCalledWith(
      '/datasets/kb-2/documents/url',
      { url: 'https://example.com/report', title: '公开报告' },
      { timeout: KNOWLEDGE_INGEST_TIMEOUT_MS },
    )
  })

  it('adds the async queue contract for local documents', async () => {
    const file = new File(['queued'], 'queued.md', { type: 'text/markdown' })

    await uploadKnowledgeDocument('kb-3', file, { reviewBeforeIndex: true, asyncIngest: true })

    expect(apiPostMock).toHaveBeenCalledWith(
      '/knowledge/kb-3/documents?async=true',
      expect.objectContaining({ review_before_index: true }),
      { timeout: KNOWLEDGE_INGEST_TIMEOUT_MS },
    )
  })

  it('adds the async queue contract for web documents', async () => {
    await uploadKnowledgeUrl('kb-4', 'https://example.com/queued', '异步网页', {
      reviewBeforeIndex: true,
      asyncIngest: true,
    })

    expect(apiPostMock).toHaveBeenCalledWith(
      '/datasets/kb-4/documents/url?async=true',
      { url: 'https://example.com/queued', title: '异步网页', review_before_index: true },
      { timeout: KNOWLEDGE_INGEST_TIMEOUT_MS },
    )
  })
})
