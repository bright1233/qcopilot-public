import { expect, test } from '@playwright/test'

const envelope = (data: unknown) => ({
  code: 0,
  message: 'ok',
  request_id: 'e2e_report_template_navigation',
  data,
})

const emptyPage = { items: [], total: 0, page: 1, page_size: 20 }

test.describe('报告模板编辑器返回与未保存状态', () => {
  test.beforeEach(async ({ page }) => {
    await page.route('**/api/v1/auth/me', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(
          envelope({ id: 'admin-1', name: '管理员', email: 'admin@example.com', role: 'admin', status: 'active', permissions: ['*'] }),
        ),
      })
    })
    await page.route('**/api/v1/projects**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(
          envelope({
            items: [
              {
                id: 'project-001',
                name: '报告回归项目',
                description: '用于报告模板导航回归测试',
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
    await page.route('**/api/v1/reports**', async (route) => {
      const pathname = new URL(route.request().url()).pathname
      const data = pathname.endsWith('/storage/summary')
        ? { used_bytes: 0, capacity_bytes: null, usage_percent: null, status: 'measured_only', measurement_basis: '回归测试' }
        : pathname.endsWith('/reports/exports')
          ? { items: [], total: 0 }
          : emptyPage
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope(data)) })
    })
    await page.route('**/api/v1/storage/summary**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(
          envelope({
            used_bytes: 0,
            capacity_bytes: null,
            usage_percent: null,
            status: 'measured_only',
            measurement_basis: '回归测试',
          }),
        ),
      })
    })
    await page.addInitScript(() => {
      window.localStorage.setItem(
        'qcopilot.auth.session',
        JSON.stringify({
          access_token: 'e2e-token',
          refresh_token: 'e2e-refresh',
          token_type: 'bearer',
          expires_in: 3600,
          user: { id: 'admin-1', name: '管理员', email: 'admin@example.com', role: 'admin', status: 'active', permissions: ['*'] },
        }),
      )
    })
  })

  test('未修改新模板时直接返回进入前的报告中心页面', async ({ page }) => {
    await page.goto('/reports?section=mine')
    await expect(page.getByRole('heading', { name: '模板库' })).toBeVisible()
    await page.getByRole('button', { name: '新建模板' }).first().click()

    await expect(page).toHaveURL(/\/reports\/templates\/create\?returnTo=/)
    await expect(page.getByText('尚未保存', { exact: true })).toBeVisible()

    let dialogCount = 0
    page.on('dialog', async (dialog) => {
      dialogCount += 1
      await dialog.dismiss()
    })
    await page.getByRole('button', { name: '报告中心' }).click()

    await expect(page).toHaveURL(/\/reports\?section=mine$/)
    expect(dialogCount).toBe(0)
  })

  test('实际修改模板后返回仍会提示未保存修改', async ({ page }) => {
    await page.goto('/reports?section=mine')
    await page.getByRole('button', { name: '新建模板' }).first().click()
    await expect(page.getByText('尚未保存', { exact: true })).toBeVisible()

    await page.locator('.editor-top input').fill('已修改的报告模板')
    await expect(page.getByText('未保存修改', { exact: true })).toBeVisible()

    let dialogMessage = ''
    page.once('dialog', async (dialog) => {
      dialogMessage = dialog.message()
      await dialog.dismiss()
    })
    await page.getByRole('button', { name: '报告中心' }).click()
    await expect.poll(() => dialogMessage).toBe('模板存在未保存修改，确定离开吗？')
    await expect(page).toHaveURL(/\/reports\/templates\/create\?returnTo=/)
  })
})
