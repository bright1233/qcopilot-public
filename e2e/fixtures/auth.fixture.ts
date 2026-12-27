import { expect as baseExpect, test as base } from '@playwright/test'

export const e2eAuthSession = {
  access_token: 'e2e-token',
  refresh_token: 'e2e-refresh',
  token_type: 'bearer' as const,
  expires_in: 3600,
  user: {
    id: 'admin-1',
    name: '管理员',
    email: 'admin@example.com',
    role: 'admin',
    status: 'active',
    permissions: ['*'],
  },
}

const envelope = (data: unknown) => ({
  code: 0,
  message: 'ok',
  request_id: 'e2e_auth_fixture',
  data,
})

/**
 * Authenticated fixture for business E2E tests.
 * Login form behavior remains covered by auth-routing.spec.ts.
 */
export const test = base.extend({
  page: async ({ page }, use) => {
    await page.context().addInitScript((session) => {
      window.localStorage.setItem('qcopilot.auth.session', JSON.stringify(session))
    }, e2eAuthSession)
    await page.route('**/api/v1/auth/me', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(envelope(e2eAuthSession.user)),
      })
    })
    page.on('requestfailed', (request) => {
      console.warn(`[e2e requestfailed] ${request.method()} ${request.url()} ${request.failure()?.errorText ?? ''}`)
    })
    page.on('console', (entry) => {
      if (entry.type() === 'error' || entry.type() === 'warning') console.warn(`[e2e console:${entry.type()}] ${entry.text()}`)
    })
    page.on('pageerror', (error) => {
      console.warn(`[e2e pageerror] ${error.message}`)
    })
    await use(page)
  },
})

export const expect = baseExpect
