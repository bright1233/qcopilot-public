import { expect, test } from './fixtures/auth.fixture'

const envelope = (data: unknown) => ({
  code: 0,
  message: 'ok',
  request_id: 'e2e_algorithm_management',
  data,
})

const algorithm = (index: number) => ({
  id: `raster.test_${index}`,
  name: `raster.test_${index}`,
  label: `测试算法 ${index}`,
  description: '用于算法管理页面回归测试',
  category: 'raster',
  version: 'v1',
  current_version: 'v1',
  status: 'published',
  published: true,
  enabled: true,
  scenario_tags: ['空间分析'],
  runtime_requirements: { runtime_status: { status: 'ready' } },
  input_ports: [{ name: 'input', data_type: 'AnyRaster' }],
  output_ports: [{ name: 'output', data_type: 'AnyRaster' }],
  handler: 'raster_tools.test',
  execution_backend: 'rasterio',
  resource_class: 'cpu_light',
  schema_fingerprint: `test-${index}`,
})

test.describe('算法管理页面', () => {
  test('keeps the page fixed while the catalog scrolls and opens details', async ({ page }) => {
    const items = Array.from({ length: 32 }, (_, index) => algorithm(index + 1))
    await page.route('**/api/v1/projects**', (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(envelope({ items: [], total: 0, page: 1, page_size: 100 })),
      }),
    )
    await page.route('**/api/v1/algorithms**', (route) =>
      route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(envelope({ items, total: items.length, categories: ['raster'], statuses: ['published'] })),
      }),
    )

    await page.goto('/algorithms')
    const list = page.getByRole('region', { name: '算法目录' })
    await expect(page.locator('.algorithm-row')).toHaveCount(32)

    const headerTop = await page.locator('.page-header').evaluate((element) => element.getBoundingClientRect().top)
    await list.evaluate((element) => {
      element.scrollTop = element.scrollHeight
    })

    await expect(page.locator('.algorithm-row').last()).toBeVisible()
    expect(await list.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
    expect(await page.locator('.algorithms-viewport').evaluate((element) => element.scrollTop)).toBe(0)
    expect(await page.locator('.page-header').evaluate((element) => element.getBoundingClientRect().top)).toBe(headerTop)

    await page.locator('.algorithm-row').last().click()
    await expect(page.getByRole('heading', { name: '测试算法 32' })).toBeVisible()
  })
})
