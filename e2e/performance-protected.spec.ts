import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { expect, test, type Page } from '@playwright/test'

type ProtectedSample = {
  route: string
  expected: string
  status: number
  domContentLoadedMs: number
  loadEventMs: number
  resourceCount: number
  transferSizeBytes: number
}

const session = {
  access_token: 'performance-token',
  refresh_token: 'performance-refresh',
  token_type: 'bearer',
  expires_in: 3600,
  user: { id: 'performance-user', name: '性能验收用户', email: 'performance@example.com', role: 'admin', status: 'active', permissions: ['*'] },
}

const envelope = (data: unknown): string => JSON.stringify({ code: 0, message: 'ok', request_id: 'performance_protected', data })

const project = {
  id: 'project_001',
  name: '胶东金矿找矿预测项目',
  description: '生产页面性能验收样例',
  type: '找矿预测',
  status: 'active',
  updated_at: '2026-09-12T10:00:00Z',
  member_count: 1,
}

const knowledgeBase = {
  id: 'kb-perf',
  name: '地矿报告库',
  description: '性能验收样例',
  project_id: 'project_001',
  documents: 0,
  chunks: 0,
  embedding_model: 'configured',
  updated_at: '2026-09-12T10:00:00Z',
  status: '待配置',
  storage: '0.00 GB',
}

const setupApi = async (page: Page): Promise<void> => {
  await page.context().addInitScript((value) => {
    window.localStorage.setItem('qcopilot.auth.session', JSON.stringify(value))
  }, session)
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const method = request.method()
    const pathname = url.pathname
    if (pathname === '/api/v1/auth/me') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope(session.user) })
      return
    }
    if (pathname === '/api/v1/projects' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope({ items: [project], total: 1, page: 1, page_size: 20 }) })
      return
    }
    if (pathname === '/api/v1/projects/project_001' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope(project) })
      return
    }
    if (pathname === '/api/v1/projects/project_001/layers' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope({ groups: [] }) })
      return
    }
    if (pathname === '/api/v1/knowledge' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope({ items: [knowledgeBase], total: 1, page: 1, page_size: 20 }) })
      return
    }
    if (pathname === '/api/v1/knowledge/kb-perf/documents' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope({ items: [], total: 0, page: 1, page_size: 20 }) })
      return
    }
    if (pathname === '/api/v1/knowledge/kb-perf/pipeline-runs' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope({ items: [], total: 0, page: 1, page_size: 20 }) })
      return
    }
    if (pathname === '/api/v1/knowledge/kb-perf/chunks' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope({ items: [], total: 0, page: 1, page_size: 20 }) })
      return
    }
    if (pathname === '/api/v1/knowledge/pipeline-node-types' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope([]) })
      return
    }
    if (pathname === '/api/v1/knowledge/kb-perf/pipeline-definition' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope({ schema_version: 1, revision: 1, status: 'draft', nodes: [], edges: [] }) })
      return
    }
    if (pathname === '/api/v1/runtime-contract' && method === 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: envelope({ version: 'performance', conversation_snapshot: true }) })
      return
    }
    // Header/status-bar calls are not part of the measured page payload.
    await route.fulfill({ status: 200, contentType: 'application/json', body: envelope({ items: [], total: 0, page: 1, page_size: 20 }) })
  })
}

test('记录受保护业务页面生产构建基线', async ({ browser }) => {
  const pages = [
    { route: '/projects', expected: 'h1' },
    { route: '/project/project_001', expected: '.workspace-map-area' },
    { route: '/knowledge/kb-perf/pipeline', expected: 'h1' },
    { route: '/reports/templates/create', expected: '.template-editor' },
  ]
  const samples: ProtectedSample[] = []
  for (const target of pages) {
    const context = await browser.newContext()
    const page = await context.newPage()
    await setupApi(page)
    const response = await page.goto(target.route, { waitUntil: 'load' })
    await expect(page.locator(target.expected)).toBeVisible({ timeout: 15_000 })
    const timing = await page.evaluate(() => {
      const navigation = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined
      const resources = performance.getEntriesByType('resource') as PerformanceResourceTiming[]
      return {
        domContentLoadedMs: navigation?.domContentLoadedEventEnd ?? 0,
        loadEventMs: navigation?.loadEventEnd ?? 0,
        resourceCount: resources.length,
        transferSizeBytes: resources.reduce((total, item) => total + (item.transferSize || 0), 0),
      }
    })
    samples.push({ route: target.route, expected: target.expected, status: response?.status() ?? 0, ...timing })
    await context.close()
  }
  const evidencePath = path.resolve('runtime/stage5/evidence/frontend-protected-performance.json')
  await mkdir(path.dirname(evidencePath), { recursive: true })
  await writeFile(evidencePath, JSON.stringify({ status: 'PROTECTED_BASELINE_CAPTURED', captured_at: new Date().toISOString(), cache: 'cold-context-per-route', samples }, null, 2), 'utf8')
  expect(samples).toHaveLength(pages.length)
  expect(samples.every((sample) => sample.status >= 200 && sample.status < 400)).toBe(true)
  expect(samples.every((sample) => sample.loadEventMs > 0 && sample.loadEventMs < 5_000)).toBe(true)
  const transferBudget = process.env.E2E_SERVER_MODE === 'preview' ? 8_000_000 : 40_000_000
  expect(samples.every((sample) => sample.transferSizeBytes < transferBudget)).toBe(true)
})
