import { expect, test } from './fixtures/auth.fixture'
import { gotoWorkflowList } from './helpers/navigation'

const envelope = (data: unknown) => ({
  code: 0,
  message: 'ok',
  request_id: 'e2e_workflow_navigation',
  data,
})

test.describe('工作流编辑器返回与未保存状态', () => {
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
                name: '工作流导航回归项目',
                description: '用于工作流导航回归测试',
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
      if (new URL(route.request().url()).pathname.endsWith('/workflow-template-001')) {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(
            envelope({
              id: 'workflow-template-001',
              project_id: 'project-001',
              name: '导航恢复模板工作流',
              description: '用于验证工作流编辑器返回路径。',
              category: '空间分析',
              node_count: 2,
              updated_at: '2026-09-06T10:00:00Z',
              creator: 'admin',
              status: 'draft',
              version: 1,
              visibility: 'private',
              is_template: true,
              nodes: [
                {
                  id: 'node-1',
                  tool_name: 'buffer',
                  tool_version: 'v1',
                  label: '缓冲区分析',
                  position: { x: 80, y: 85 },
                  params: { distance: 2000 },
                  inputs: {},
                },
                {
                  id: 'node-2',
                  tool_name: 'output',
                  tool_version: 'v1',
                  label: '结果图层',
                  position: { x: 325, y: 85 },
                  params: { format: 'GeoJSON' },
                  inputs: {},
                },
              ],
              edges: [{ id: 'edge-1', source_node_id: 'node-1', target_node_id: 'node-2' }],
            }),
          ),
        })
        return
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(
          envelope({
            items: [
              {
                id: 'workflow-template-001',
                project_id: 'project-001',
                name: '导航恢复模板工作流',
                description: '用于验证工作流编辑器返回路径。',
                category: '空间分析',
                node_count: 2,
                updated_at: '2026-09-06T10:00:00Z',
                creator: 'admin',
                status: 'draft',
                version: 1,
                visibility: 'private',
                is_template: true,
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
  })

  test('未修改新工作流时返回原页签并恢复搜索条件', async ({ page }) => {
    await gotoWorkflowList(page, '/workflows?section=templates&q=导航')
    await page.getByRole('button', { name: '新建工作流' }).click()

    await expect(page).toHaveURL(/\/workflows\/create\?returnTo=/)
    await expect(page.getByText('尚未保存', { exact: true })).toBeVisible()

    let dialogCount = 0
    page.on('dialog', async (dialog) => {
      dialogCount += 1
      await dialog.dismiss()
    })
    await page.getByRole('button', { name: '工作流管理' }).click()

    await expect(page).toHaveURL(/\/workflows\?section=templates&q=/)
    expect(new URL(page.url()).searchParams.get('q')).toBe('导航')
    expect(dialogCount).toBe(0)
  })

  test('修改节点参数后离开会提示并允许确认放弃修改', async ({ page }) => {
    await gotoWorkflowList(page, '/workflows?section=mine')
    await page.getByRole('button', { name: '新建工作流' }).click()
    await expect(page.locator('.vue-flow__node-default').first()).toBeVisible()

    await page.locator('.vue-flow__node-default').first().click()
    const parameterInput = page.locator('.node-config input').first()
    await expect(parameterInput).toBeVisible()
    await parameterInput.fill('3000')

    let dialogMessage = ''
    page.on('dialog', async (dialog) => {
      dialogMessage = dialog.message()
      await dialog.accept()
    })
    await page.getByRole('button', { name: '工作流管理' }).click()
    await expect(page.getByRole('dialog', { name: '节点配置尚未保存' })).toBeVisible()
    await page.getByRole('button', { name: '放弃修改' }).click()

    await expect(page).toHaveURL(/\/workflows\?section=mine/)
    expect(dialogMessage).toBe('')
  })

  test('从执行记录进入编辑器后返回原执行记录页面', async ({ page }) => {
    await gotoWorkflowList(page, '/workflows?section=templates&q=导航')
    await expect(page.getByText('导航恢复模板工作流', { exact: true })).toBeVisible()

    await page.locator('.workflow-card-actions .ant-btn').first().click({ force: true })
    await expect(page).toHaveURL(/\/workflows\/workflow-template-001\/executions\?returnTo=/)
    await expect(page.getByRole('heading', { name: /导航恢复模板工作流 · 执行记录/ })).toBeVisible()

    await page.getByRole('button', { name: '返回编辑器' }).click()
    await expect(page).toHaveURL(/\/workflows\/workflow-template-001\/edit\?returnTo=/)
    await expect(page.getByText('服务端版本已保存', { exact: true })).toBeVisible()

    await page.getByRole('button', { name: '执行记录' }).click()
    await expect(page).toHaveURL(/\/workflows\/workflow-template-001\/executions\?returnTo=/)
  })
})
