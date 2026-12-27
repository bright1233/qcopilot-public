import { mkdir, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { expect, test } from '@playwright/test'

const API_BASE_URL = process.env.REAL_API_BASE_URL ?? 'http://127.0.0.1:8002/api/v1'

const selectedLayers = [
  {
    id: 'stage75_faults',
    project_id: 'project_001',
    name: '脱敏断裂线',
    layer_type: 'vector',
    geometry_type: 'LineString',
    crs: 'EPSG:3857',
    format: 'postgis',
    storage_uri: 'postgis://qcopilot_stage4/stage75_faults',
    feature_count: 2,
    fields: { id: 'integer', fault_id: 'character varying', class: 'character varying' },
    metadata: { storage_kind: 'postgis', schema: 'qcopilot_stage4', table: 'stage75_faults', data_source_id: 'stage75_postgis', read_only: true },
  },
  {
    id: 'stage75_au_anomaly',
    project_id: 'project_001',
    name: '脱敏 Au 异常面',
    layer_type: 'vector',
    geometry_type: 'Polygon',
    crs: 'EPSG:3857',
    format: 'postgis',
    storage_uri: 'postgis://qcopilot_stage4/stage75_au_anomaly',
    feature_count: 1,
    fields: { id: 'integer', anomaly_id: 'character varying', grade: 'double precision' },
    metadata: { storage_kind: 'postgis', schema: 'qcopilot_stage4', table: 'stage75_au_anomaly', data_source_id: 'stage75_postgis', read_only: true },
  },
  {
    id: 'stage75_dem',
    project_id: 'project_001',
    name: '脱敏 DEM',
    layer_type: 'raster',
    geometry_type: 'Raster',
    crs: 'EPSG:3857',
    format: 'geotiff',
    storage_uri: 'data-asset://stage75_dem_asset',
    bbox: [0, 0, 6400, 6400],
    raster: { width: 64, height: 64, band_count: 1, dtype: 'float32', nodata: null, resolution_x: 100, resolution_y: 100, crs: 'EPSG:3857', transform: [100, 0, 0, 0, -100, 6400], bbox: [0, 0, 6400, 6400] },
    fields: {},
    metadata: { storage_kind: 'asset', asset_id: 'stage75_dem_asset', filename: 'stage75_dem.tif', read_only: true },
  },
]

const workflowDefinition = (suffix: string) => ({
  workflow_id: `e2e_real_${suffix}`,
  version: 1,
  name: '真实浏览器空间分析链',
  description: '真实 API 浏览器验收：断裂缓冲与 DEM 坡度。',
  project_id: 'project_001',
  inputs: [],
  nodes: [
    { id: 'fault_buffer', tool_name: 'vector.buffer', tool_version: 'v1', label: '断裂缓冲', inputs: { input: { layer_id: 'stage75_faults' } }, params: { distance: 2000, distance_unit: 'm', segments: 8 }, retry_policy: { max_attempts: 1 } },
    { id: 'slope', tool_name: 'raster.slope', tool_version: 'v1', label: '坡度计算', inputs: { dem: { layer_id: 'stage75_dem' } }, params: { unit: 'degree' }, retry_policy: { max_attempts: 1 } },
  ],
  edges: [],
  outputs: [
    { name: 'vector_buffer', data_type: 'AnyVector', source_node_id: 'fault_buffer', source_port: 'output', required: true },
    { name: 'slope_raster', data_type: 'AnyRaster', source_node_id: 'slope', source_port: 'output', required: true },
  ],
  metadata: { stage: 'next-iteration-stage1', real_validation: true },
  created_by: 'e2e-real-user',
  source_type: 'manual',
})

async function loginRealApi(page: import('@playwright/test').Page): Promise<void> {
  const password = process.env.E2E_ADMIN_PASSWORD as string
  const identifier = process.env.E2E_IDENTIFIER ?? 'e2e-real-user@qcopilot.local'
  await page.goto('/login')
  await page.evaluate(() => window.localStorage.clear())
  await page.getByPlaceholder('请输入用户名').fill(identifier)
  await page.getByPlaceholder('请输入密码').fill(password)
  await page.getByRole('button', { name: '登录 QCopilot' }).click()
  await expect(page).toHaveURL(/\/projects$/)
}

test.describe('QCopilot real API flow', () => {
  test.describe.configure({ timeout: 180_000 })
  test.skip(!process.env.E2E_ADMIN_PASSWORD, 'E2E_ADMIN_PASSWORD is required for the real API E2E')

  test('logs in against the production API and renders projects', async ({ page }) => {
    const identifier = process.env.E2E_IDENTIFIER ?? 'e2e-real-user@qcopilot.local'

    const password = process.env.E2E_ADMIN_PASSWORD as string
    await page.addInitScript(() => window.localStorage.clear())
    await page.goto('/login')
    await page.getByPlaceholder('请输入用户名').fill(identifier)
    await page.getByPlaceholder('请输入密码').fill(password)

    const loginResponse = page.waitForResponse((response) => {
      const url = new URL(response.url())
      return url.pathname.endsWith('/api/v1/auth/login')
    })
    const projectsResponse = page.waitForResponse((response) => {
      const url = new URL(response.url())
      return url.pathname.endsWith('/api/v1/projects')
    })
    await page.getByRole('button', { name: '登录 QCopilot' }).click()
    expect((await loginResponse).status()).toBe(200)
    expect((await projectsResponse).status()).toBe(200)

    await expect(page).toHaveURL(/\/projects$/)
    await expect(page.getByRole('heading', { name: '我的项目' })).toBeVisible()
    await expect(page.locator('.project-count')).toContainText('共')
    expect(
      await page.evaluate(() => Boolean(window.localStorage.getItem('qcopilot.auth.session'))),
    ).toBe(true)
  })

  test('executes and recovers the real vector and raster workflow from a browser session', async ({ page }) => {
    await loginRealApi(page)
    await page.goto('/knowledge/kb_stage75_project_a/pipeline')
    await expect(page.getByRole('heading', { name: /处理流程/ })).toBeVisible({ timeout: 30_000 })
    await page.goto('/project/project_001')
    await expect(page.getByText('脱敏断裂线').first()).toBeVisible({ timeout: 30_000 })

    const definitions = [0, 1, 2].map((index) => workflowDefinition(`round_${index}_${Date.now()}`))
    const results = await page.evaluate(async ({ apiBaseUrl, layers, definitions }) => {
      const session = JSON.parse(window.localStorage.getItem('qcopilot.auth.session') ?? '{}') as { access_token?: string }
      if (!session.access_token) throw new Error('browser auth session was not created')
      const headers = { 'Content-Type': 'application/json', Authorization: `Bearer ${session.access_token}` }
      const request = async (path: string, init: RequestInit = {}): Promise<any> => {
        const response = await fetch(`${apiBaseUrl}${path}`, { ...init, headers: { ...headers, ...(init.headers ?? {}) } })
        const body = await response.json()
        if (!response.ok || body.code !== 0) throw new Error(`${response.status} ${path}: ${body.message ?? JSON.stringify(body)}`)
        return body.data
      }
      const runs: Array<{ runId: string; status: string; layers: number; draftId: string; revision: number }> = []
      const nodeTypes = await request('/knowledge/pipeline-node-types')
      const pipelineDefinition = await request('/knowledge/kb_stage75_project_a/pipeline-definition')
      const pipelineValidation = await request('/knowledge/pipeline-definitions/validate', { method: 'POST', body: JSON.stringify(pipelineDefinition) })
      const pipelinePreview = await request('/knowledge/pipeline-definitions/preview', { method: 'POST', body: JSON.stringify({ definition: pipelineDefinition, node_id: pipelineDefinition.nodes.find((node: { type?: string }) => node.type === 'chunk.text')?.id, sample_text: 'NE向断裂控制金矿化。' }) })
      if (nodeTypes.length < 10 || pipelineDefinition.nodes.length < 10 || !pipelineValidation.valid || pipelinePreview.index_written) throw new Error('real knowledge pipeline contract is not ready')
      for (const workflow of definitions) {
        const validation = await request('/workflows/validate', { method: 'POST', body: JSON.stringify({ workflow, selected_layers: layers, confirmed: true }) })
        if (!validation.valid) throw new Error(`workflow validation failed: ${JSON.stringify(validation.issues)}`)
        const draft = await request('/workflows/drafts', { method: 'POST', body: JSON.stringify({ project_id: 'project_001', workflow }) })
        const saved = await request(`/workflows/drafts/${encodeURIComponent(draft.draft_id)}`)
        const updated = await request(`/workflows/drafts/${encodeURIComponent(draft.draft_id)}`, { method: 'PATCH', body: JSON.stringify({ workflow, expected_revision: saved.revision }) })
        const accepted = await request('/workflows/execute', { method: 'POST', body: JSON.stringify({ workflow, project_id: 'project_001', confirmed: true, selected_layers: layers, input_values: {} }) })
        const deadline = Date.now() + 120_000
        let run: any = null
        while (Date.now() < deadline) {
          run = await request(`/workflow-runs/${encodeURIComponent(accepted.run_id)}`)
          if (['completed', 'failed', 'cancelled'].includes(run.status)) break
          await new Promise((resolve) => window.setTimeout(resolve, 1000))
        }
        if (!run || run.status !== 'completed') throw new Error(`workflow ${accepted.run_id} ended with ${run?.status ?? 'timeout'}`)
        runs.push({ runId: accepted.run_id, status: run.status, layers: (run.layers ?? []).length, draftId: updated.draft_id, revision: updated.revision })
      }
      return { runs, knowledgePipeline: { nodeTypes: nodeTypes.length, nodes: pipelineDefinition.nodes.length, valid: pipelineValidation.valid, previewIndexWritten: pipelinePreview.index_written } }
    }, { apiBaseUrl: API_BASE_URL, layers: selectedLayers, definitions })

    await mkdir(path.resolve('runtime/stage1/evidence'), { recursive: true })
    await writeFile(path.resolve('runtime/stage1/evidence/stage1-browser-workflow.json'), JSON.stringify({ status: 'REAL_BROWSER_PASS', captured_at: new Date().toISOString(), runs: results.runs, knowledgePipeline: results.knowledgePipeline }, null, 2), 'utf8')
    expect(results.runs).toHaveLength(3)
    expect(results.runs.every((item) => item.status === 'completed' && item.layers > 0 && item.revision === 2)).toBe(true)
    expect(results.knowledgePipeline).toMatchObject({ valid: true })
  })
})
