import { expect, test } from './fixtures/auth.fixture'

const envelope = (data: unknown) => ({
  code: 0,
  message: 'ok',
  request_id: 'e2e_workflow_theme',
  data,
})

test.describe('工作流主题与布局回归', () => {
  test.beforeEach(async ({ page }) => {
    await page.route('**/api/v1/projects**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(
          envelope({
            items: [
              {
                id: 'project-001',
                name: '主题回归项目',
                description: '用于工作流主题回归测试',
                status: 'active',
                updated_at: '2026-09-06T10:00:00Z',
                member_count: 1,
              },
            ],
            total: 1,
            page: 1,
            page_size: 20,
          }),
        ),
      })
    })
    await page.route('**/api/v1/workflows**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(
          envelope({
            items: [
              {
                id: 'workflow-theme-001',
                project_id: 'project-001',
                name: '主题同步回归工作流',
                description: '验证工作流列表和编辑器在主题切换后的表现。',
                category: '空间分析',
                node_count: 2,
                updated_at: '2026-09-06T10:00:00Z',
                creator: 'admin',
                status: 'published',
                version: 1,
                visibility: 'private',
                is_template: false,
                nodes: [],
                edges: [],
              },
            ],
            total: 1,
            page: 1,
            page_size: 20,
          }),
        ),
      })
    })
    await page.route('**/api/v1/workflow-runs**', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope([])) })
    })
    await page.route('**/api/v1/gis-tools**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(
          envelope([
            {
              name: 'buffer',
              version: 'v1',
              label: '缓冲区分析',
              category: 'vector',
              description: '生成空间缓冲区。',
              risk_level: 'low',
              parameter_schema: { properties: { distance: { default: 2000 } } },
            },
            {
              name: 'output',
              version: 'v1',
              label: '结果图层',
              category: 'output',
              description: '输出结果图层。',
              risk_level: 'low',
              parameter_schema: { properties: { format: { default: 'GeoJSON' } } },
            },
          ]),
        ),
      })
    })
    await page.addInitScript(() => {
      window.localStorage.setItem('qcopilot.theme', 'dark')
    })
  })

  test('列表页搜索区不再被页签横向滚动容器挤压', async ({ page }) => {
    await page.goto('/workflows')
    await expect(page.getByRole('heading', { name: '工作流管理' })).toBeVisible()
    await expect(page.locator('.workflow-tab-scroll')).toBeVisible()
    await expect(page.locator('.workflow-search')).toBeVisible()

    const toolbarOverflow = await page.locator('.workflow-toolbar').evaluate((element) => element.scrollWidth > element.clientWidth)
    expect(toolbarOverflow).toBe(false)
  })

  test('编辑器画布、节点面板和默认节点在主题切换后保持同步', async ({ page }) => {
    await page.goto('/workflows/create')
    await expect(page.locator('.workflow-canvas')).toBeVisible()
    await expect(page.locator('.node-palette')).toBeVisible()
    await expect(page.locator('.node-config')).toBeVisible()
    await expect(page.locator('.vue-flow__node-default').first()).toBeVisible()

    const darkCanvas = await page.locator('.workflow-canvas').evaluate((element) => getComputedStyle(element).backgroundColor)
    expect(darkCanvas).not.toBe('rgba(0, 0, 0, 0)')
    const defaultNodeBackground = await page
      .locator('.vue-flow__node-default')
      .first()
      .evaluate((element) => getComputedStyle(element).backgroundColor)
    expect(defaultNodeBackground).toBe('rgba(0, 0, 0, 0)')

    await page.locator('.theme-toggle').click()
    await expect.poll(() => page.locator('html').getAttribute('data-theme')).toBe('light')
    const lightCanvas = await page.locator('.workflow-canvas').evaluate((element) => getComputedStyle(element).backgroundColor)
    expect(lightCanvas).not.toBe(darkCanvas)
    await expect(page.locator('.node-palette')).toHaveCSS('background-color', 'rgb(255, 255, 255)')
    await expect(page.locator('.node-config')).toHaveCSS('background-color', 'rgb(255, 255, 255)')
  })
})
