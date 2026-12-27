import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { expect, test } from './fixtures/auth.fixture'
import type { Route } from '@playwright/test'

const envelope = (data: unknown) => ({ code: 0, message: 'ok', request_id: 'virtual_list_perf', data })
const totalSegments = 500

const segments = Array.from({ length: totalSegments }, (_, index) => ({
  id: `segment-${index + 1}`,
  document_id: 'document-virtual',
  knowledge_base_id: 'kb-virtual',
  position: index + 1,
  chunk_type: 'text_chunk',
  content: `地矿样例分块 ${index + 1}：断裂构造、矿化蚀变与空间统计结果。`,
  answer: null,
  keywords: ['地矿', '性能基线'],
  metadata: {},
  token_count: 32,
  embedding_status: 'ready',
  fts_status: 'ready',
  enabled: true,
  hit_count: 0,
  heading_path: ['性能基线', `分组 ${Math.floor(index / 25) + 1}`],
  page_start: Math.floor(index / 10) + 1,
  page_end: Math.floor(index / 10) + 1,
}))

test('500 条知识库分块只渲染视口窗口', async ({ page }) => {
  const respondKnowledgeBase = async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(
        envelope({
          items: [
            {
              id: 'kb-virtual',
              name: '虚拟列表性能基线库',
              description: '500 条分块性能验收',
              project_id: 'project-virtual',
              documents: 1,
              chunks: totalSegments,
              embedding_model: 'qwen',
              updated_at: '2026-09-25T12:00:00Z',
              created_at: '2026-09-25T12:00:00Z',
              status: 'ready',
              storage: '1 MB',
            },
          ],
          total: 1,
          page: 1,
          page_size: 20,
        }),
      ),
    })
  }
  await page.route('**/api/v1/knowledge', respondKnowledgeBase)
  await page.route('**/api/v1/knowledge?*', respondKnowledgeBase)
  await page.route('**/api/v1/knowledge/kb-virtual/documents', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(
        envelope({
          items: [
            {
              id: 'document-virtual',
              name: '500 条性能样例.txt',
              type: 'txt',
              status: 'waiting_review',
              display_status: 'waiting_review',
              pages: '50',
              uploaded_at: '2026-09-25T12:00:00Z',
              word_count: 16000,
              token_count: 20000,
              chunk_count: totalSegments,
              enabled: true,
            },
          ],
          total: 1,
          page: 1,
          page_size: 20,
        }),
      ),
    })
  })
  await page.route('**/api/v1/knowledge/kb-virtual/pipeline-runs', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope({ items: [], total: 0, page: 1, page_size: 20 })),
    })
  })
  await page.route('**/api/v1/knowledge/kb-virtual/chunks**', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope({ items: [], total: 0, page: 1, page_size: 20 })),
    })
  })
  await page.route('**/api/v1/datasets/kb-virtual/documents/document-virtual/segments**', async (route) => {
    const pageNumber = Number(new URL(route.request().url()).searchParams.get('page') ?? '1')
    const start = (pageNumber - 1) * 100
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(envelope({ items: segments.slice(start, start + 100), total: totalSegments, page: pageNumber, page_size: 100 })),
    })
  })

  await page.goto('/knowledge/kb-virtual/documents/document-virtual/chunks/review')
  await expect(page.getByRole('heading', { name: '500 条性能样例.txt' })).toBeVisible()
  await expect(page.locator('.chunk-item').first()).toBeVisible()

  const initialRendered = await page.locator('.chunk-item').count()
  const contentHeight = await page.locator('.virtual-list-content').evaluate((element) => element.getBoundingClientRect().height)
  expect(initialRendered).toBeLessThan(30)
  expect(contentHeight).toBeGreaterThan(80_000)

  await page.locator('.chunk-list').evaluate((element) => {
    element.scrollTop = element.scrollHeight
    element.dispatchEvent(new Event('scroll'))
  })
  await expect(page.locator('.chunk-item').last()).toContainText('#500')
  const scrolledRendered = await page.locator('.chunk-item').count()

  const evidencePath = path.resolve('runtime/stage5/evidence/frontend-virtual-list.json')
  await mkdir(path.dirname(evidencePath), { recursive: true })
  await writeFile(
    evidencePath,
    JSON.stringify(
      {
        status: 'VIRTUAL_LIST_BASELINE_CAPTURED',
        captured_at: new Date().toISOString(),
        total_segments: totalSegments,
        initial_rendered: initialRendered,
        scrolled_rendered: scrolledRendered,
        content_height_px: contentHeight,
      },
      null,
      2,
    ),
    'utf8',
  )
})
