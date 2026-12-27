import { expect, test } from '@playwright/test'

/**
 * Opt-in real-browser execution gate.  The test deliberately uses the
 * assistant's own confirmation flow, then checks that the Celery result is
 * materialized in the project layer tree.  It does not publish or archive a
 * catalog workflow.
 */
test.describe('real workflow execution', () => {
  test.skip(
    !process.env.E2E_REAL_EXECUTION || !process.env.E2E_ADMIN_PASSWORD,
    'set E2E_REAL_EXECUTION=1 and E2E_ADMIN_PASSWORD to run the protected browser probe',
  )
  test.describe.configure({ timeout: 600_000 })

  test('executes the planned DAG and shows result layers on the map workspace', async ({ page }) => {
    const password = process.env.E2E_ADMIN_PASSWORD as string
    const projectId = process.env.E2E_PROJECT_ID ?? 'project_001'
    const rounds = Number.parseInt(process.env.E2E_REAL_EXECUTION_ROUNDS ?? '1', 10)
    if (!Number.isInteger(rounds) || rounds < 1 || rounds > 3) {
      throw new Error('E2E_REAL_EXECUTION_ROUNDS must be an integer between 1 and 3')
    }
    await page.goto('/login')
    await page.getByPlaceholder('请输入用户名').fill(process.env.E2E_IDENTIFIER ?? 'admin')
    await page.getByPlaceholder('请输入密码').fill(password)
    await page.getByRole('button', { name: '登录 QCopilot' }).click()
    await expect(page).toHaveURL(/\/projects$/)

    await page.goto(`/project/${projectId}`)
    const copilot = page.locator('.copilot-panel').last()
    await expect(copilot).toBeVisible({ timeout: 30_000 })
    for (let round = 1; round <= rounds; round += 1) {
      const goal = `阶段三浏览器实算验收-${Date.now()}-${round}：先裁剪 DEM，再计算坡度`
      await copilot.getByTitle('新建会话').click()
      await copilot.locator('.mode-trigger').click()
      await page.getByRole('menuitem', { name: '工作流规划' }).click()
      await copilot.locator('.composer-wrap textarea').fill(goal)
      await copilot.locator('.send-button').click()

      await copilot.getByText('查看执行详情', { exact: true }).last().click()
      await expect(copilot.getByRole('button', { name: '确认执行' }).last()).toBeVisible({ timeout: 120_000 })
      await copilot.getByRole('button', { name: '确认执行' }).last().click()

      const planCard = copilot.locator('.plan-card').last()
      await expect(planCard).toBeVisible({ timeout: 120_000 })
      await planCard.getByRole('button', { name: '确认执行' }).click()
      await expect(page.locator('.embedded-workflow')).toBeVisible({ timeout: 30_000 })

      // The execution response is asynchronous in production; the workbench
      // polls the run and adds returned artifacts to the same layer store that
      // drives both the tree and the map renderer.
      await expect(page.locator('.resource-item').filter({ hasText: goal }).first()).toBeVisible({
        timeout: 180_000,
      })
      const legend = page.locator('.map-legend')
      if (!(await legend.getByText(goal, { exact: false }).isVisible().catch(() => false))) {
        await page.locator('.map-legend .legend-toggle').click()
      }
      await expect(legend).toContainText(goal)
    }
  })

})
