import { describe, expect, it } from 'vitest'
import type { Edge, Node } from '@vue-flow/core'
import { useWorkflowHistory, type WorkflowGraphState } from './useWorkflowHistory'
import type { WorkflowNodeData } from '@/types'

const state = (x: number, edges: Edge[] = []): WorkflowGraphState => ({
  nodes: [
    {
      id: 'node-a',
      type: 'default',
      position: { x, y: 20 },
      data: { tool: 'vector.buffer', label: '缓冲', category: '空间分析', params: {} },
    } as Node<WorkflowNodeData>,
  ],
  edges,
})

describe('workflow history', () => {
  it('restores graph mutations through undo and redo', () => {
    const history = useWorkflowHistory()
    const before = state(10)
    const after = state(120)

    history.checkpoint(before)
    expect(history.undo(after)?.nodes[0]?.position.x).toBe(10)
    expect(history.redo(before)?.nodes[0]?.position.x).toBe(120)
  })

  it('deduplicates identical checkpoints', () => {
    const history = useWorkflowHistory()
    history.checkpoint(state(10))
    history.checkpoint(state(10))

    expect(history.undo(state(20))).not.toBeNull()
    expect(history.undo(state(10))).toBeNull()
  })
})
