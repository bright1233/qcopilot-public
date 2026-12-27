import { expect, type Page } from '@playwright/test'

const workflowListResponse = (page: Page) =>
  page.waitForResponse((response) => {
    const url = new URL(response.url())
    return url.pathname === '/api/v1/workflows' && response.request().method() === 'GET' && response.ok()
  })

export async function gotoWorkflowList(page: Page, path: string): Promise<void> {
  const workflowsResponse = workflowListResponse(page)
  await page.goto(path, { waitUntil: 'domcontentloaded' })
  await workflowsResponse
  await expect(page).toHaveURL(/\/workflows(?:\?|$)/)
  await expect(page.getByRole('heading', { name: '工作流管理' })).toBeVisible()
  await expect(page.locator('.workflow-card, .empty-workflows').first()).toBeVisible()
}
