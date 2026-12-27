import { expect, test } from './fixtures/auth.fixture'

const envelope = (data: unknown) => ({
  code: 0,
  message: 'ok',
  request_id: 'e2e_workflow_planning',
  data,
})

const workflowId = 'wf-e2e-buffer'
const taskId = 'task-e2e-buffer'
const conversationId = 'conv-e2e-buffer'

const definition = {
  workflow_id: workflowId,
  version: 1,
  name: '断层 2km 缓冲工作流',
  description: '根据当前项目可见断层生成缓冲区。',
  project_id: 'project_001',
  inputs: [],
  nodes: [
    {
      id: 'buffer',
      tool_name: 'vector.buffer',
      tool_version: 'v1',
      label: '生成缓冲区',
      position: { x: 320, y: 120 },
      inputs: { input: { layer_id: 'fault-f1' } },
      params: { distance: 2000, distance_unit: 'm', segments: 8, dissolve: false },
      metadata: {},
    },
  ],
  edges: [],
  outputs: [{ name: 'result', data_type: 'AnyVector', source_node_id: 'buffer', source_port: 'output' }],
  metadata: { source: 'e2e' },
  created_by: 'admin-1',
  source_type: 'ai_generated',
}

const task = {
  id: taskId,
  project_id: 'project_001',
  conversation_id: conversationId,
  type: 'workflow',
  status: 'running',
  progress: 20,
  message: '正在规划任务',
}

const sse = (event: string, data: Record<string, unknown>, sequence: number): string =>
  `data: ${JSON.stringify({
    event,
    task_id: taskId,
    conversation_id: conversationId,
    sequence,
    event_id: `${taskId}:${sequence}`,
    data,
  })}\n\n`

test.describe('工作流规划对话闭环', () => {
  test('自然语言规划生成真实定义并从卡片确认执行到结果图层', async ({ page }) => {
    let chatRequest: Record<string, unknown> | null = null
    let executeRequest: Record<string, unknown> | null = null

    await page.route('**/api/v1/**', async (route) => {
      const request = route.request()
      const url = new URL(request.url())
      const method = request.method()
      const pathname = url.pathname

      if (pathname === '/api/v1/auth/me') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(
            envelope({ id: 'admin-1', name: '管理员', email: 'admin@example.com', role: 'admin', status: 'active', permissions: ['*'] }),
          ),
        })
        return
      }
      if (pathname === '/api/v1/runtime-contract') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(envelope({ version: 'e2e', conversation_snapshot: true })),
        })
        return
      }
      if (pathname === '/api/v1/projects' && method === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(
            envelope({
              items: [
                {
                  id: 'project_001',
                  name: '胶东金矿找矿预测项目',
                  description: 'E2E 工作流规划项目',
                  status: 'active',
                  updated_at: '2026-09-12T10:00:00Z',
                  member_count: 1,
                },
              ],
              total: 1,
              page: 1,
              page_size: 100,
            }),
          ),
        })
        return
      }
      if (pathname === '/api/v1/workflows' && method === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(envelope({ items: [], total: 0, page: 1, page_size: 100 })),
        })
        return
      }
      if (pathname === '/api/v1/projects/project_001' && method === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(
            envelope({
              id: 'project_001',
              name: '胶东金矿找矿预测项目',
              description: 'E2E 工作流规划项目',
              status: 'active',
              updated_at: '2026-09-12T10:00:00Z',
              member_count: 1,
            }),
          ),
        })
        return
      }
      if (pathname === '/api/v1/projects/project_001/layers' && method === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(
            envelope({
              groups: [
                {
                  id: 'geology',
                  name: '地质',
                  children: [
                    { id: 'fault-f1', name: '断层（F1级）', type: 'vector', geometry_type: 'LineString', visible: true, category: '断层' },
                    { id: 'geology', name: '岩浆岩分布', type: 'vector', geometry_type: 'Polygon', visible: true, category: '地质' },
                  ],
                },
              ],
            }),
          ),
        })
        return
      }
      if (pathname === '/api/v1/projects/project_001/conversations' && method === 'GET') {
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope({ items: [] })) })
        return
      }
      if (pathname === '/api/v1/copilot/chat/stream' && method === 'POST') {
        chatRequest = JSON.parse(request.postData() ?? '{}') as Record<string, unknown>
        const body = [
          sse('task.start', { task }, 1),
          sse('workflow.generated', { workflow: definition, validation: { valid: true, issues: [] } }, 2),
          sse('message.complete', { content: '工作流定义已生成。' }, 3),
          sse('task.complete', { answer: '工作流定义已生成，可确认执行。' }, 4),
        ].join('')
        await route.fulfill({ status: 200, contentType: 'text/event-stream', body })
        return
      }
      if (pathname === '/api/v1/gis-tools' && method === 'GET') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(
            envelope([
              {
                name: 'vector.buffer',
                version: 'v1',
                label: '缓冲区',
                category: 'vector',
                description: '对矢量图层执行受控距离缓冲。',
                risk_level: 'low',
                input_ports: [{ name: 'input', data_type: 'AnyVector', required: true }],
                output_ports: [{ name: 'output', data_type: 'AnyVector', required: false }],
                parameter_schema: { properties: { distance: { type: 'number', default: 2000 } } },
              },
            ]),
          ),
        })
        return
      }
      if (pathname === '/api/v1/workflows/drafts' && method === 'POST') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(
            envelope({
              draft_id: 'draft-e2e-buffer',
              project_id: 'project_001',
              workflow_id: workflowId,
              conversation_id: conversationId,
              task_id: taskId,
              name: definition.name,
              description: definition.description,
              workflow: definition,
              revision: 1,
              status: 'editing',
            }),
          ),
        })
        return
      }
      if (pathname === '/api/v1/workflows/validate' && method === 'POST') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(envelope({ valid: true, issues: [], requires_confirmation: false })),
        })
        return
      }
      if (pathname === '/api/v1/workflows/execute' && method === 'POST') {
        executeRequest = JSON.parse(request.postData() ?? '{}') as Record<string, unknown>
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(
            envelope({
              run_id: 'run-e2e-buffer',
              status: 'completed',
              progress: 100,
              artifacts: {},
              node_statuses: { buffer: 'completed' },
              layers: [
                { id: 'workflow-layer-e2e', name: '断层 2km 缓冲结果', layer_type: 'vector', metadata: { feature_key: 'prediction' } },
              ],
            }),
          ),
        })
        return
      }
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope([])) })
    })

    await page.goto('/project/project_001', { waitUntil: 'domcontentloaded' })
    const copilot = page.locator('.panel-copilot')
    await expect(copilot).toBeVisible({ timeout: 15_000 })
    await expect(copilot.locator('.floating-panel-title strong')).toHaveText('QCopilot 助手')

    await copilot.getByRole('button', { name: /智能问答/ }).click()
    await page.getByRole('menuitem', { name: '工作流规划' }).click()
    await copilot.locator('.composer-wrap textarea').fill('对断层做2km缓冲')
    await copilot.locator('.send-button').click()

    await expect(page.getByText('查看执行详情', { exact: true })).toBeVisible()
    await copilot.getByText('查看执行详情', { exact: true }).click()
    await expect(copilot.getByText('生成缓冲区', { exact: true })).toBeVisible()

    await copilot.getByRole('button', { name: '确认执行' }).click()
    await expect.poll(() => chatRequest?.selected_layer_ids).toEqual(['fault-f1', 'geology'])
    await expect
      .poll(() => (executeRequest?.selected_layers as Array<{ id: string }> | undefined)?.map((item) => item.id))
      .toEqual(['fault-f1', 'geology'])
    await expect(page.locator('.embedded-workflow')).toBeVisible()
    await expect(page.locator('.embedded-workflow').getByText('生成缓冲区', { exact: true })).toBeVisible()
  })
})
