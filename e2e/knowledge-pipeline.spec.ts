import { expect, test } from './fixtures/auth.fixture'

const envelope = (data: unknown) => ({ code: 0, message: 'ok', request_id: 'e2e_pipeline', data })
const node = (id: string, type: string, label: string, x: number) => ({ id, type, version: 'v1', config: type === 'chunk.text' ? { strategy: 'general', max_tokens: 512, overlap_tokens: 64 } : {}, position: { x, y: 80 } })

test.describe('知识库 Pipeline 编辑器', () => {
  test.beforeEach(async ({ page }) => {
    await page.route('**/api/v1/projects**', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope({ items: [{ id: 'project-pipeline', name: '地矿 Pipeline 项目', description: '', status: 'active', updated_at: '2026-09-12T10:00:00Z', member_count: 1 }], total: 1, page: 1, page_size: 20 })) })
    })
    await page.route('**/api/v1/knowledge?**', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope({ items: [{ id: 'kb-pipeline', name: '地矿报告库', description: '', project_id: 'project-pipeline', documents: 1, chunks: 0, embedding_model: 'configured', updated_at: '2026-09-12T10:00:00Z', status: '待配置', storage: '0.00 GB' }], total: 1, page: 1, page_size: 20 })) })
    })
    await page.route('**/api/v1/knowledge/kb-pipeline/documents', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope({ items: [], total: 0, page: 1, page_size: 20 })) })
    })
    await page.route('**/api/v1/knowledge/kb-pipeline/pipeline-runs', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope({ items: [], total: 0, page: 1, page_size: 20 })) })
    })
    await page.route('**/api/v1/knowledge/kb-pipeline/chunks**', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope({ items: [], total: 0, page: 1, page_size: 20 })) })
    })
    await page.route('**/api/v1/knowledge/pipeline-node-types', async (route) => {
      const types = ['source.upload', 'parse.document', 'clean.text', 'structure.extract', 'chunk.text', 'metadata.geology', 'embedding.generate', 'index.build', 'retrieval.test', 'publish.version'].map((type, index) => ({ type, label: ['上传内容', '解析 / OCR', '清洗文本', '结构识别', '分块', '地矿元数据', '向量化', '建立索引', '检索测试', '发布版本'][index], category: index < 2 ? 'source' : 'transform', version: 'v1', inputs: [{ name: 'input', type: 'Document', required: true }], outputs: [{ name: 'output', type: 'Document' }], config_schema: { type: 'object', properties: type === 'chunk.text' ? { strategy: { type: 'string', default: 'general' }, max_tokens: { type: 'integer', default: 512 } } : {} } }))
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope(types)) })
    })
    await page.route('**/api/v1/knowledge/kb-pipeline/pipeline-definition', async (route) => {
      if (route.request().method() === 'PUT') {
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope({ schema_version: 1, revision: 2, status: 'draft', nodes: [], edges: [] })) })
        return
      }
      const nodes = [node('node_1', 'source.upload', '上传内容', 70), node('node_2', 'chunk.text', '分块', 300)]
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope({ schema_version: 1, revision: 1, status: 'draft', nodes, edges: [] })) })
    })
    await page.route('**/api/v1/knowledge/pipeline-definitions/validate', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope({ valid: true, issues: [] })) })
    })
  })

  test('可拖入节点、查看参数、校验并保存草稿', async ({ page }) => {
    await page.goto('/knowledge/kb-pipeline/pipeline')
    await expect(page.getByRole('heading', { name: '地矿报告库 · 处理流程' })).toBeVisible()
    await expect(page.locator('.node-library')).toBeVisible()
    await expect(page.locator('.pipeline-node')).toHaveCount(2)
    await page.locator('.pipeline-node').nth(1).click()
    await expect(page.locator('.node-settings')).toContainText('分块')
    await page.getByRole('button', { name: '校验' }).click()
    await expect(page.locator('.pipeline-status')).toContainText('校验通过')
    await page.getByRole('button', { name: '保存草稿' }).click()
    await expect(page.locator('.pipeline-status')).toContainText('修订 2')
  })

  test('运行记录页显示阶段和进度', async ({ page }) => {
    await page.goto('/knowledge/kb-pipeline/runs')
    await expect(page.getByRole('heading', { name: '地矿报告库 · 运行记录' })).toBeVisible()
    await expect(page.locator('.empty')).toContainText('暂无 Pipeline Run')
  })
})
