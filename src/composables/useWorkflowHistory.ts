import { computed, shallowRef } from 'vue'
import type { Edge, Node } from '@vue-flow/core'
import type { WorkflowNodeData } from '@/types'

export interface WorkflowGraphState {
  nodes: Node<WorkflowNodeData>[]
  edges: Edge[]
}

const cloneGraph = (state: WorkflowGraphState): WorkflowGraphState =>
  JSON.parse(
    JSON.stringify({
      nodes: state.nodes.map((node) => ({ ...node, selected: false })),
      edges: state.edges.map((edge) => ({ ...edge, selected: false })),
    }),
  ) as WorkflowGraphState

const fingerprint = (state: WorkflowGraphState): string => JSON.stringify(cloneGraph(state))

export function useWorkflowHistory(limit = 50) {
  const undoStack = shallowRef<WorkflowGraphState[]>([])
  const redoStack = shallowRef<WorkflowGraphState[]>([])

  const checkpoint = (state: WorkflowGraphState): void => {
    const snapshot = cloneGraph(state)
    const previous = undoStack.value.at(-1)
    if (previous && fingerprint(previous) === fingerprint(snapshot)) return
    undoStack.value = [...undoStack.value, snapshot].slice(-limit)
    redoStack.value = []
  }

  const undo = (current: WorkflowGraphState): WorkflowGraphState | null => {
    const previous = undoStack.value.at(-1)
    if (!previous) return null
    undoStack.value = undoStack.value.slice(0, -1)
    redoStack.value = [...redoStack.value, cloneGraph(current)]
    return cloneGraph(previous)
  }

  const redo = (current: WorkflowGraphState): WorkflowGraphState | null => {
    const next = redoStack.value.at(-1)
    if (!next) return null
    redoStack.value = redoStack.value.slice(0, -1)
    undoStack.value = [...undoStack.value, cloneGraph(current)].slice(-limit)
    return cloneGraph(next)
  }

  const clear = (): void => {
    undoStack.value = []
    redoStack.value = []
  }

  return {
    canUndo: computed(() => undoStack.value.length > 0),
    canRedo: computed(() => redoStack.value.length > 0),
    checkpoint,
    undo,
    redo,
    clear,
  }
}
