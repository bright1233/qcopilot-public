import { expect, test } from '@playwright/test'

/**
 * Opt-in real-browser check for the dialog -> planner -> workbench seam.
 * It intentionally stops after opening the editable draft; no workflow is
 * saved, published, or executed by this test.
 */
test.describe('real workflow planning handoff', () => {
  test.skip(
    !process.env.E2E_REAL_PLANNING || !process.env.E2E_ADMIN_PASSWORD,
    'set E2E_REAL_PLANNING=1 and E2E_ADMIN_PASSWORD to run the protected browser probe',
  )
  test.describe.configure({ timeout: 180_000 })

  test('plans from the assistant and opens an auditable editable draft', async ({ page }) => {
    const draftRequests: Array<Record<string, unknown>> = []
    page.on('request', (request) => {
      if (new URL(request.url()).pathname === '/api/v1/workflows/drafts' && request.method() === 'POST') {
        try {
          draftRequests.push(JSON.parse(request.postData() ?? '{}') as Record<string, unknown>)
        } catch {
          // The assertion below will fail with an empty request if the body is malformed.
        }
      }
    })

    const password = process.env.E2E_ADMIN_PASSWORD as string
    await page.goto('/login')
    await page.getByPlaceholder('请输入用户名').fill(process.env.E2E_IDENTIFIER ?? 'admin')
    await page.getByPlaceholder('请输入密码').fill(password)
    await page.getByRole('button', { name: '登录 QCopilot' }).click()
    await expect(page).toHaveURL(/\/projects$/)

    await page.goto('/project/project_001')
    const copilot = page.locator('.copilot-panel').last()
    await expect(copilot).toBeVisible({ timeout: 30_000 })
    await copilot.getByTitle('新建会话').click()
    await copilot.locator('.mode-trigger').click()
    await page.getByRole('menuitem', { name: '工作流规划' }).click()
    await copilot.locator('.composer-wrap textarea').fill('阶段二交接：先裁剪 DEM，再计算坡度')
    await copilot.locator('.send-button').click()

    await copilot.getByText('查看执行详情', { exact: true }).last().click()
    await expect(copilot.getByRole('button', { name: '确认执行' }).last()).toBeVisible({ timeout: 120_000 })
    await copilot.getByRole('button', { name: '确认执行' }).last().click()
    await expect(copilot.getByText(/规划审计/).last()).toBeVisible({ timeout: 120_000 })
    await copilot.getByText('在工作台打开', { exact: true }).last().click()

    await expect(page.locator('.embedded-workflow')).toBeVisible({ timeout: 30_000 })
    await expect.poll(() => draftRequests.length).toBeGreaterThan(0)
    const draft = draftRequests.at(-1) as Record<string, unknown>
    expect(typeof draft.planning_audit_id).toBe('string')
    expect(String(draft.planning_audit_id)).toMatch(/^planning_/)
    expect((draft.workflow as Record<string, unknown>).metadata).toMatchObject({
      planning_audit_id: draft.planning_audit_id,
    })
  })
})
