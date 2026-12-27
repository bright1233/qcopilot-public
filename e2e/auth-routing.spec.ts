import { expect, test } from '@playwright/test'

test.describe('QCopilot authentication boundary', () => {
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.clear()
    })
  })

  test('redirects protected routes to login and preserves the destination', async ({ page }) => {
    await page.goto('/workflows')

    await expect(page).toHaveURL(/\/login\?redirect=(?:%2F|\/)workflows$/)
    await expect(page.getByRole('heading', { name: '欢迎回到 QCopilot' })).toBeVisible()
    await expect(page.getByPlaceholder('请输入用户名')).toBeVisible()
    await expect(page.getByPlaceholder('请输入密码')).toBeVisible()
  })

  test('surfaces a server authentication failure without creating a session', async ({ page }) => {
    await page.route('**/api/v1/auth/login', async (route) => {
      await route.fulfill({
        status: 401,
        contentType: 'application/json',
        body: JSON.stringify({ code: 40101, message: 'invalid credentials', request_id: 'e2e_auth' }),
      })
    })

    await page.goto('/login')
    await page.getByPlaceholder('请输入用户名').fill('e2e-invalid')
    await page.getByPlaceholder('请输入密码').fill('e2e-invalid-password')
    await page.getByRole('button', { name: '登录 QCopilot' }).click()

    await expect(page.getByRole('alert')).toContainText('invalid credentials')
    expect(await page.evaluate(() => window.localStorage.getItem('qcopilot.auth.session'))).toBeNull()
  })
})
