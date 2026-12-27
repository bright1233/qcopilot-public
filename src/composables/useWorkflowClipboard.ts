import type { Edge, Node } from '@vue-flow/core'
import type { WorkflowNodeData } from '@/types'

const STORAGE_KEY = 'qcopilot-workflow-clipboard'
const KIND = 'qcopilot/workflow-nodes'

interface ClipboardPayload {
  kind: typeof KIND
  version: 1
  nodes: Node<WorkflowNodeData>[]
  edges: Edge[]
}

const nextId = (prefix: string): string =>
  `${prefix}_${typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID().replaceAll('-', '').slice(0, 18) : Date.now().toString(36)}`

export function useWorkflowClipboard() {
  const serialize = (nodes: Node<WorkflowNodeData>[], edges: Edge[]): string => {
    const selectedIds = new Set(nodes.map((node) => node.id))
    const payload: ClipboardPayload = {
      kind: KIND,
      version: 1,
      nodes: structuredClone(nodes.map((node) => ({ ...node, selected: false }))),
      edges: structuredClone(edges.filter((edge) => selectedIds.has(edge.source) && selectedIds.has(edge.target))),
    }
    return JSON.stringify(payload)
  }

  const copy = async (nodes: Node<WorkflowNodeData>[], edges: Edge[]): Promise<void> => {
    if (!nodes.length) return
    const text = serialize(nodes, edges)
    localStorage.setItem(STORAGE_KEY, text)
    try {
      await navigator.clipboard?.writeText(text)
    } catch {
      // The local fallback keeps copy/paste available when clipboard permission is denied.
    }
  }

  const read = async (): Promise<ClipboardPayload | null> => {
    let text: string | undefined
    try {
      text = (await navigator.clipboard?.readText()) ?? ''
    } catch {
      // Browser clipboard access is optional; the local fallback is read below.
    }
    if (!text) text = localStorage.getItem(STORAGE_KEY) ?? ''
    try {
      const parsed = JSON.parse(text) as ClipboardPayload
      return parsed.kind === KIND && parsed.version === 1 && Array.isArray(parsed.nodes) ? parsed : null
    } catch {
      return null
    }
  }

  const paste = async (anchor: { x: number; y: number }): Promise<{ nodes: Node<WorkflowNodeData>[]; edges: Edge[] } | null> => {
    const payload = await read()
    if (!payload?.nodes.length) return null
    const minX = Math.min(...payload.nodes.map((node) => node.position.x))
    const minY = Math.min(...payload.nodes.map((node) => node.position.y))
    const idMap = new Map(payload.nodes.map((node) => [node.id, nextId('node')]))
    return {
      nodes: payload.nodes.map((node) => ({
        ...structuredClone(node),
        id: idMap.get(node.id)!,
        position: { x: anchor.x + node.position.x - minX, y: anchor.y + node.position.y - minY },
        selected: true,
      })),
      edges: payload.edges.map((edge) => ({
        ...structuredClone(edge),
        id: nextId('edge'),
        source: idMap.get(edge.source)!,
        target: idMap.get(edge.target)!,
        selected: false,
      })),
    }
  }

  return { copy, paste, read }
}
