import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { expect, test } from '@playwright/test'

type NavigationSample = {
  route: string
  status: number
  domContentLoadedMs: number
  loadEventMs: number
  resourceCount: number
  transferSizeBytes: number
}

test('记录冷缓存前端导航基线', async ({ browser }) => {
  const routes = ['/login', '/projects']
  const samples: NavigationSample[] = []

  for (const route of routes) {
    const context = await browser.newContext()
    const page = await context.newPage()
    const response = await page.goto(route, { waitUntil: 'load' })
    await page.waitForTimeout(100)
    const timing = await page.evaluate(() => {
      const navigation = performance.getEntriesByType('navigation')[0] as
        | PerformanceNavigationTiming
        | undefined
      const resources = performance.getEntriesByType('resource') as PerformanceResourceTiming[]
      return {
        domContentLoadedMs: navigation?.domContentLoadedEventEnd ?? 0,
        loadEventMs: navigation?.loadEventEnd ?? 0,
        resourceCount: resources.length,
        transferSizeBytes: resources.reduce((total, item) => total + (item.transferSize || 0), 0),
      }
    })
    samples.push({
      route,
      status: response?.status() ?? 0,
      ...timing,
    })
    await context.close()
  }

  const evidencePath = path.resolve('runtime/stage5/evidence/frontend-performance.json')
  await mkdir(path.dirname(evidencePath), { recursive: true })
  await writeFile(
    evidencePath,
    JSON.stringify(
      {
        status: 'BASELINE_CAPTURED',
        captured_at: new Date().toISOString(),
        cache: 'cold-context-per-route',
        samples,
      },
      null,
      2,
    ),
    'utf8',
  )

  expect(samples).toHaveLength(routes.length)
  expect(samples.every((sample) => sample.status >= 200 && sample.status < 400)).toBe(true)
  expect(samples.every((sample) => sample.loadEventMs > 0 && sample.loadEventMs < 5_000)).toBe(true)
  const transferBudget = process.env.E2E_SERVER_MODE === 'preview' ? 8_000_000 : 40_000_000
  expect(samples.every((sample) => sample.transferSizeBytes < transferBudget)).toBe(true)
})
