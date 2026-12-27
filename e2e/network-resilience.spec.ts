import { expect, test } from '@playwright/test'

const session = {
  access_token: 'e2e-network-token',
  refresh_token: 'e2e-network-refresh',
  token_type: 'bearer',
  expires_in: 3600,
  user: {
    id: 'user-network',
    name: '网络验收用户',
    email: 'network@example.com',
    role: 'admin',
    status: 'active',
    permissions: ['*'],
  },
}

test.describe('QCopilot network and provider-mode boundaries', () => {
  test('does not silently fall back to mock data after an API outage, then recovers when the API returns', async ({ page }) => {
    test.setTimeout(60_000)
    let requestCount = 0
    let apiAvailable = false
    await page.route('**/api/v1/projects**', async (route) => {
      requestCount += 1
      if (!apiAvailable) {
        await route.abort('failed')
        return
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          code: 0,
          message: 'ok',
          request_id: 'e2e_network_recovery',
          data: {
            items: [
              {
                id: 'network-project',
                name: '网络恢复验收项目',
                type: '空间分析',
                description: 'API 恢复后的真实响应',
                status: 'active',
                updated_at: '2026-09-26T14:00:00Z',
                member_count: 1,
                color: '#2f80ed',
              },
            ],
            total: 1,
            page: 1,
            page_size: 20,
          },
        }),
      })
    })
    await page.addInitScript((value) => {
      window.localStorage.setItem('qcopilot.auth.session', JSON.stringify(value))
    }, session)

    await page.goto('/projects')
    await expect(page.getByRole('heading', { name: '我的项目' })).toBeVisible({ timeout: 20_000 })
    await expect(page.getByRole('alert')).toBeVisible({ timeout: 20_000 })
    expect(await page.locator('.project-card').count()).toBe(0)

    apiAvailable = true
    await page.reload()
    await expect(page.locator('.project-card').filter({ hasText: '网络恢复验收项目' })).toBeVisible()
    expect(requestCount).toBeGreaterThanOrEqual(2)
  })
})
