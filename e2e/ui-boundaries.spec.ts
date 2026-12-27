import { expect, test } from '@playwright/test'

test.describe('QCopilot UI boundaries', () => {
  test('unknown URLs are redirected to login when no session exists', async ({ page }) => {
    await page.addInitScript(() => window.localStorage.clear())
    await page.goto('/not-a-real-page')

    await expect(page).toHaveURL(/\/login\?redirect=(?:%2F|\/)not-a-real-page$/)
    await expect(page.getByRole('heading', { name: '欢迎回到 QCopilot' })).toBeVisible()
  })

  test('retired product routes render the not-found page', async ({ page }) => {
    await page.route('**/auth/me**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          code: 0,
          message: 'ok',
          request_id: 'e2e_me',
          data: { id: 'user-1', name: '普通用户', email: 'user@example.com', role: 'user', status: 'active', permissions: ['project.read'] },
        }),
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
          user: { id: 'user-1', name: '普通用户', email: 'user@example.com', role: 'user', status: 'active', permissions: ['project.read'] },
        }),
      )
    })
    await page.goto('/agent-traces')

    await expect(page).toHaveURL(/\/agent-traces$/)
    await expect(page.getByRole('heading', { name: '页面不存在' })).toBeVisible()
  })

  test('a server 401 clears the session and returns to login', async ({ page }) => {
    await page.route('**/auth/me**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          code: 0,
          message: 'ok',
          request_id: 'e2e_me',
          data: { id: 'admin-1', name: '管理员', email: 'admin@example.com', role: 'admin', status: 'active', permissions: ['*'] },
        }),
      })
    })
    await page.route('**/api/v1/projects**', async (route) => {
      await route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ code: 40101, message: 'expired' }) })
    })
    await page.addInitScript(() => {
      window.localStorage.setItem(
        'qcopilot.auth.session',
        JSON.stringify({ access_token: 'expired-token', refresh_token: 'refresh', token_type: 'bearer', expires_in: 3600, user: { id: 'admin-1', name: '管理员', email: 'admin@example.com', role: 'admin', status: 'active', permissions: ['*'] } }),
      )
    })
    await page.goto('/projects')

    await expect(page).toHaveURL(/\/login\?redirect=/)
    expect(await page.evaluate(() => window.localStorage.getItem('qcopilot.auth.session'))).toBeNull()
  })
})
