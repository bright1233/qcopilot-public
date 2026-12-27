// @vitest-environment jsdom

import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useWorkflowWorkbenchStore } from './workflowWorkbench'
import type { WorkflowNodeData, WorkflowPlanPayload } from '@/types'

vi.mock('@/api/client', () => ({
  isApiMode: () => false,
}))

vi.mock('@/services/workflow.service', () => ({
  getWorkflowNodeLibrary: vi.fn(
    async () =>
      [
        {
          tool: 'buffer',
          label: '缓冲区分析',
          category: '空间分析',
          toolVersion: 'v1',
          params: { distance: 2000 },
        },
        {
          tool: 'output',
          label: '结果图层',
          category: '输出',
          toolVersion: 'v1',
          params: { format: 'GeoJSON' },
        },
      ] satisfies WorkflowNodeData[],
  ),
}))

const plan: WorkflowPlanPayload = {
  title: '断层缓冲区工作流',
  summary: '验证规划转换和草稿保存。',
  draftId: 'draft-e2e-001',
  planningAuditId: 'planning_test_001',
  revision: 3,
  steps: [
    { index: 1, label: '缓冲区分析', detail: '生成 2km 缓冲区' },
    { index: 2, label: '结果输出', detail: '输出 GeoJSON 图层' },
  ],
  estimatedTime: '约 4 分钟',
  definition: {
    inputs: [{ name: 'fault_input', data_type: 'AnyVector', required: true }],
    nodes: [
      {
        id: 'buffer-1',
        tool_name: 'buffer',
        tool_version: 'v1',
        label: '断层缓冲区',
        position: { x: 100, y: 120 },
        params: { distance: 2000 },
        inputs: { source: { layer_id: 'faults' } },
      },
      {
        id: 'output-1',
        tool_name: 'output',
        tool_version: 'v1',
        label: '输出结果',
        position: { x: 360, y: 120 },
        params: { format: 'GeoJSON' },
      },
    ],
    edges: [{ id: 'edge-1', source_node_id: 'buffer-1', target_node_id: 'output-1' }],
    outputs: [{ name: 'result', data_type: 'AnyVector', source_node_id: 'output-1', source_port: 'output' }],
    metadata: { scenario: 'geoscience' },
    created_by: 'planner',
    source_type: 'ai_generated',
  },
}

describe('workflowWorkbench store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    window.localStorage.clear()
  })

  it('converts a workflow plan into nodes and edges while preserving the clean baseline', async () => {
    const store = useWorkflowWorkbenchStore()

    await store.openPlan(plan, 'project-001', 'conversation-001', 'task-001')

    expect(store.name).toBe('断层缓冲区工作流')
    expect(store.projectId).toBe('project-001')
    expect(store.revision).toBe(3)
    expect(store.nodes.map((node) => node.id)).toEqual(['buffer-1', 'output-1'])
    expect(store.edges[0]).toBeDefined()
    expect(store.edges[0]!).toMatchObject({ source: 'buffer-1', target: 'output-1' })
    expect(store.nodes[0]?.data?.inputs).toEqual({ source: { layer_id: 'faults' } })
    expect(store.inputs).toEqual(plan.definition?.inputs)
    expect(store.outputs).toEqual(plan.definition?.outputs)
    expect(store.sourceType).toBe('ai_generated')
    expect(store.planningAuditId).toBe('planning_test_001')
    expect(store.buildDefinition().metadata).toMatchObject({ scenario: 'geoscience' })
    expect(store.buildDefinition().metadata).toMatchObject({ planning_audit_id: 'planning_test_001' })
    expect(store.buildDefinition().outputs).toEqual(plan.definition?.outputs)
    expect(store.dirty).toBe(false)
  })

  it('autosaves local drafts and clears dirty state after a new graph edit', async () => {
    const store = useWorkflowWorkbenchStore()
    await store.openPlan(plan, 'project-001')

    const firstNode = store.nodes[0]!
    store.setGraph(
      [
        {
          ...firstNode,
          data: { ...firstNode.data!, label: '修改后的缓冲区' } as WorkflowNodeData,
        },
        store.nodes[1]!,
      ],
      store.edges,
    )
    expect(store.dirty).toBe(true)

    await store.autosave()

    expect(store.dirty).toBe(false)
    expect(store.lastSavedAt).not.toBeNull()
    expect(window.localStorage.getItem('qcopilot.workflow.draft:project-001:draft-e2e-001')).toContain('修改后的缓冲区')
  })

  it('derives manual workflow outputs and preserves configured output layer metadata', async () => {
    const store = useWorkflowWorkbenchStore()
    await store.openPlan(
      {
        ...plan,
        definition: { ...plan.definition, outputs: [] },
      },
      'project-001',
    )

    expect(store.buildDefinition().outputs).toEqual([
      { name: 'result', data_type: 'Artifact', source_node_id: 'output-1', source_port: 'output' },
    ])

    const outputNode = store.nodes[1]!
    store.setGraph(
      [
        store.nodes[0]!,
        {
          ...outputNode,
          data: {
            ...outputNode.data!,
            workflowOutputPorts: ['output'],
            outputAliases: { output: '候选区域' },
            outputLayers: { output: { name: '候选区域中间结果', level: 'intermediate', visible: true } },
          },
        },
      ],
      store.edges,
    )

    expect(store.buildDefinition().outputs).toEqual([
      { name: '候选区域', data_type: 'Artifact', source_node_id: 'output-1', source_port: 'output' },
    ])
    const builtNode = store.buildDefinition().nodes[1] as { metadata?: { output_layers?: unknown } } | undefined
    expect(builtNode?.metadata?.output_layers).toMatchObject({
      output: { name: '候选区域中间结果', level: 'intermediate', visible: true },
    })
  })

  it('keeps a text-only task plan non-executable instead of guessing algorithms', async () => {
    const store = useWorkflowWorkbenchStore()

    await store.openPlan(
      {
        title: '待补充的空间分析',
        summary: '需要先确定输入图层。',
        steps: [{ index: 1, label: '空间分析', detail: '等待输入图层' }],
        estimatedTime: '待定',
      },
      'project-001',
    )

    expect(store.nodes).toHaveLength(0)
    expect(store.edges).toHaveLength(0)
    expect(store.planOnly).toBe(true)
    expect(store.canRun).toBe(false)
    expect(store.validationErrors[0]?.code).toBe('WORKFLOW_DEFINITION_PENDING')
  })
})
