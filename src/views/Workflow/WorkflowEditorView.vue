<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowLeftOutlined, DeleteOutlined, PlayCircleOutlined, RedoOutlined, SaveOutlined, UndoOutlined } from '@ant-design/icons-vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import type { Edge, Node } from '@vue-flow/core'
import AppHeader from '@/components/layout/AppHeader.vue'
import StatusBar from '@/components/layout/StatusBar.vue'
import NodePalette from '@/components/workflow/NodePalette.vue'
import WorkflowCanvas from '@/components/workflow/WorkflowCanvas.vue'
import WorkflowContextMenu, { type WorkflowCommand } from '@/components/workflow/WorkflowContextMenu.vue'
import type { WorkflowContextRequest } from '@/components/workflow/WorkflowCanvas.vue'
import NodeConfigPanel from '@/components/workflow/NodeConfigPanel.vue'
import { useWorkflowClipboard } from '@/composables/useWorkflowClipboard'
import { useWorkflowHistory } from '@/composables/useWorkflowHistory'
import { useWorkflowStore } from '@/stores/workflow'
import { useLayerStore } from '@/stores/layer'
import { useProjectStore } from '@/stores/project'
import { executeWorkflow, getWorkflowDetail, saveWorkflow, updateWorkflowDraft } from '@/services/workflow.service'
import { isApiMode } from '@/api/client'
import type { WorkflowNodeData } from '@/types'
import type { LayerItem } from '@/types'
import type { WorkflowDefinitionPayload } from '@/services/workflow.service'

const route = useRoute()
const router = useRouter()
const store = useWorkflowStore()
const layerStore = useLayerStore()
const projectStore = useProjectStore()
const selectedNode = ref<Node<WorkflowNodeData> | null>(null)
const configPanelRef = ref<InstanceType<typeof NodeConfigPanel> | null>(null)
const nodeConfigDirty = ref(false)
const pendingNode = ref<Node<WorkflowNodeData> | null>(null)
const configGuardVisible = ref(false)
const configGuardMode = ref<'selection' | 'leave'>('selection')
let pendingLeaveResolver: ((allow: boolean) => void) | null = null
const saving = ref(false)
const running = ref(false)
const loading = ref(false)
const initialized = ref(false)
const hasSavedVersion = ref(false)
const baselineSnapshot = ref('')
const log = ref(['编辑器已加载，尚未执行服务端任务'])
const error = ref('')
const nodes = ref<Node<WorkflowNodeData>[]>([])
const edges = ref<Edge[]>([])
const canvasRef = ref<InstanceType<typeof WorkflowCanvas> | null>(null)
const history = useWorkflowHistory()
const clipboard = useWorkflowClipboard()
const clipboardReady = ref(false)
const contextMenu = ref<WorkflowContextRequest & { visible: boolean }>({
  visible: false,
  target: 'pane',
  x: 0,
  y: 0,
  flowPosition: { x: 160, y: 120 },
})
const undoNotice = ref('')
let undoNoticeTimer: number | undefined
const isNewWorkflow = computed(
  () => route.path === '/workflows/create' || ['create', 'new'].includes(String(route.params.workflowId ?? '').toLowerCase()),
)
const newWorkflowId = `workflow_${Date.now()}`
const currentVersion = ref(0)
const handoffName = ref('')
const handoffDraftId = ref<string | null>(null)
const handoffRevision = ref(1)
let draftAutosaveTimer: number | undefined
const workflowName = computed(
  () =>
    handoffName.value ||
    store.workflows.find((item) => item.id === route.params.workflowId)?.name ||
    (isNewWorkflow.value ? '新建工作流' : route.params.workflowId ? String(route.params.workflowId) : '新建工作流'),
)
const projectId = computed(() => projectStore.currentProject?.id ?? String(route.params.projectId ?? projectStore.projects[0]?.id ?? ''))
const normalizeForSnapshot = (value: unknown): unknown => {
  if (Array.isArray(value)) return value.map(normalizeForSnapshot)
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .sort(([left], [right]) => left.localeCompare(right))
        .map(([key, item]) => [key, normalizeForSnapshot(item)]),
    )
  }
  return value
}
const createSnapshot = (): string =>
  JSON.stringify(
    normalizeForSnapshot({
      nodes: nodes.value.map((node) => ({
        id: node.id,
        type: node.type,
        position: { x: node.position.x, y: node.position.y },
        data: node.data ?? {},
      })),
      edges: edges.value.map((edge) => ({
        id: edge.id,
        source: edge.source,
        target: edge.target,
        sourceHandle: edge.sourceHandle ?? null,
        targetHandle: edge.targetHandle ?? null,
        data: edge.data ?? null,
      })),
    }),
  )
const dirty = computed(() => initialized.value && baselineSnapshot.value !== createSnapshot())
const itemSelected = (item: unknown): boolean => Boolean((item as { selected?: boolean }).selected)
const selectedNodes = computed((): Node<WorkflowNodeData>[] => nodes.value.filter(itemSelected))
const selectedEdges = computed((): Edge[] => edges.value.filter(itemSelected))
const selectedNodeIds = computed(() => selectedNodes.value.map((node) => node.id))
const resolveDefaultOutputNodeId = (): string => {
  for (let index = nodes.value.length - 1; index >= 0; index -= 1) {
    const node = nodes.value[index]
    if (node && !(node.data as WorkflowNodeData | undefined)?.disabled) return node.id
  }
  return ''
}
const defaultOutputNodeId = computed(resolveDefaultOutputNodeId)
const saveDisabled = computed(() => hasSavedVersion.value && !dirty.value && !nodeConfigDirty.value)
const markBaseline = (): void => {
  baselineSnapshot.value = createSnapshot()
}
const normalizeReturnPath = (value: unknown): string | null => {
  const path = Array.isArray(value) ? value[0] : value
  if (typeof path !== 'string') return null
  const pathname = path.split(/[?#]/u)[0]
  if (pathname === '/workflows' || /^\/workflows\/[^/]+\/executions$/u.test(pathname)) return path
  return null
}
const returnPath = computed(
  () =>
    normalizeReturnPath(route.query.returnTo) ??
    normalizeReturnPath(typeof window === 'undefined' ? null : window.history.state?.back) ??
    '/workflows',
)
const returnLabel = computed(() => (returnPath.value.includes('/executions') ? '执行记录' : '工作流管理'))
const createInitial = (): void => {
  const library = store.nodeLibrary
  nodes.value = library.slice(0, 6).map((data, index) => ({
    id: `node-${index + 1}`,
    type: 'default',
    position: { x: 80 + (index % 3) * 245, y: 85 + Math.floor(index / 3) * 190 },
    data: { ...data },
  }))
  edges.value = nodes.value.slice(0, -1).map((node, index) => ({
    id: `edge-${index}`,
    source: node.id,
    target: nodes.value[index + 1].id,
    sourceHandle: 'output',
    targetHandle: 'input',
    animated: true,
    data: { disabled: false },
    style: { stroke: 'var(--q-primary-hover)', strokeWidth: 2 },
  }))
}
const loadHandoff = (raw: string): boolean => {
  try {
    const payload = JSON.parse(raw) as { draftId?: string | null; revision?: number; definition?: Record<string, unknown> }
    const definition = payload.definition
    if (!definition || !Array.isArray(definition.nodes)) return false
    const library = store.nodeLibrary
    handoffName.value = String(definition.name ?? '工作流草稿')
    handoffDraftId.value = payload.draftId ?? null
    handoffRevision.value = payload.revision ?? 1
    currentVersion.value = Number(definition.version ?? 0)
    nodes.value = (definition.nodes as Array<Record<string, unknown>>).map((item, index) => {
      const tool = String(item.tool_name ?? '')
      const contract = library.find((candidate) => candidate.tool === tool)
      return {
        id: String(item.id ?? `node-${index + 1}`),
        type: 'default',
        position: (item.position as { x: number; y: number }) ?? { x: 80 + index * 245, y: 100 },
        data: {
          ...contract,
          tool,
          toolVersion: String(item.tool_version ?? contract?.toolVersion ?? 'v1'),
          label: String(item.label ?? contract?.label ?? `节点 ${index + 1}`),
          category: contract?.category ?? '空间分析',
          params: (item.params as Record<string, unknown>) ?? contract?.params ?? {},
          inputs: (item.inputs as Record<string, unknown>) ?? {},
          dataRef: (item.data_ref as WorkflowNodeData['dataRef']) ?? undefined,
          disabled: Boolean((item.metadata as Record<string, unknown> | undefined)?.disabled),
          outputAliases: (item.output_aliases as Record<string, string>) ?? {},
          outputLayers: ((item.metadata as Record<string, unknown> | undefined)?.output_layers as WorkflowNodeData['outputLayers']) ?? {},
        },
      }
    })
    edges.value = ((definition.edges as Array<Record<string, unknown>> | undefined) ?? []).map((item, index) => ({
      id: String(item.id ?? `edge-${index}`),
      source: String(item.source_node_id ?? item.source ?? ''),
      target: String(item.target_node_id ?? item.target ?? ''),
      sourceHandle: String(item.source_port ?? 'output'),
      targetHandle: String(item.target_port ?? 'input'),
      animated: true,
      data: { disabled: false },
      style: { stroke: 'var(--q-primary-hover)', strokeWidth: 2 },
    }))
    return true
  } catch {
    return false
  }
}
const addNode = (data: WorkflowNodeData): void => {
  checkpoint()
  const id = `node-${Date.now()}`
  const position = { x: 170 + (nodes.value.length % 3) * 220, y: 100 + Math.floor(nodes.value.length / 3) * 170 }
  nodes.value.push({ id, type: 'default', position, data: { ...data } })
}
const dropNode = (data: WorkflowNodeData, position: { x: number; y: number }): void => {
  nodes.value.push({ id: `node-${Date.now()}`, type: 'default', position, data: { ...data } })
}
const dataPortType = (layer: LayerItem): string => {
  if (layer.type === 'raster') return 'RasterLayer'
  const geometry = (layer.geometryType ?? '').toLowerCase()
  if (geometry.includes('point')) return 'Point'
  if (geometry.includes('line')) return 'LineString'
  if (geometry.includes('polygon')) return 'Polygon'
  return 'AnyVector'
}
const createDataNode = (layer: LayerItem, position: { x: number; y: number }): Node<WorkflowNodeData> => ({
  id: `data-${layer.id}-${Date.now()}`,
  type: 'default',
  position,
  data: {
    nodeType: 'data',
    tool: `data:${layer.id}`,
    label: layer.name,
    category: '数据输入',
    description: '项目数据图层输入节点',
    params: {},
    inputs: {},
    outputPorts: [{ name: 'output', dataType: dataPortType(layer), required: true, description: '项目图层数据' }],
    dataRef: {
      layerId: layer.id,
      layerType: layer.type === 'raster' ? 'raster' : 'vector',
      geometryType: layer.geometryType,
      crs: layer.sourceCrs,
      featureCount: layer.featureTotal,
    },
    metadata: {
      data_ref: {
        layer_id: layer.id,
        layer_type: layer.type === 'raster' ? 'raster' : 'vector',
        geometry_type: layer.geometryType,
        crs: layer.sourceCrs,
      },
    },
  },
})
const addLayer = (layer: LayerItem): void => {
  checkpoint()
  const inputNode = createDataNode(layer, {
    x: 170 + (nodes.value.length % 3) * 220,
    y: 100 + Math.floor(nodes.value.length / 3) * 170,
  })
  nodes.value.push(inputNode)
  selectedNode.value = inputNode
}
const dropLayer = (layer: LayerItem, position: { x: number; y: number }): void => {
  checkpoint()
  const inputNode = createDataNode(layer, position)
  nodes.value.push(inputNode)
  selectedNode.value = inputNode
}
const selectNode = (node: Node<WorkflowNodeData> | null): void => {
  if (node?.id === selectedNode.value?.id) return
  if (nodeConfigDirty.value) {
    pendingNode.value = node
    configGuardMode.value = 'selection'
    configGuardVisible.value = true
    return
  }
  selectedNode.value = node
}
const saveNodeDraft = (): boolean => configPanelRef.value?.saveDraft() ?? true
const cancelNodeDraft = (): void => configPanelRef.value?.cancelDraft()
const closeConfigGuard = (): void => {
  configGuardVisible.value = false
  pendingNode.value = null
  if (pendingLeaveResolver) {
    pendingLeaveResolver(false)
    pendingLeaveResolver = null
  }
}
const finishConfigGuard = (action: 'save' | 'discard' | 'continue'): void => {
  if (action === 'continue') {
    configGuardVisible.value = false
    pendingNode.value = null
    if (pendingLeaveResolver) {
      pendingLeaveResolver(false)
      pendingLeaveResolver = null
    }
    return
  }
  if (action === 'save' && !saveNodeDraft()) return
  if (action === 'discard') cancelNodeDraft()
  const target = pendingNode.value
  const mode = configGuardMode.value
  configGuardVisible.value = false
  pendingNode.value = null
  if (mode === 'leave' && pendingLeaveResolver) {
    const resolver = pendingLeaveResolver
    pendingLeaveResolver = null
    resolver(!dirty.value || window.confirm('工作流存在未保存修改，确定离开吗？'))
    return
  }
  selectedNode.value = target
}
const updateNode = (next: Node<WorkflowNodeData>): void => {
  checkpoint()
  const index = nodes.value.findIndex((node) => node.id === next.id)
  if (index >= 0) nodes.value[index] = next
  selectedNode.value = next
}
const graphState = () => ({ nodes: nodes.value, edges: edges.value })
const checkpoint = (): void => history.checkpoint(graphState())
const applyGraphState = (state: { nodes: Node<WorkflowNodeData>[]; edges: Edge[] }): void => {
  nodes.value = state.nodes
  edges.value = state.edges
  selectedNode.value = nodes.value.find(itemSelected) ?? null
}
const undo = (): void => {
  const state = history.undo(graphState())
  if (state) applyGraphState(state)
}
const undoFromNotice = (): void => {
  undo()
  undoNotice.value = ''
}
const redo = (): void => {
  const state = history.redo(graphState())
  if (state) applyGraphState(state)
}
const buildDefinition = (targetNodeId?: string): WorkflowDefinitionPayload => {
  const included = new Set(nodes.value.map((node) => node.id))
  if (targetNodeId) {
    included.clear()
    const visit = (nodeId: string): void => {
      if (included.has(nodeId)) return
      included.add(nodeId)
      edges.value.filter((edge) => edge.target === nodeId && !edge.data?.disabled).forEach((edge) => visit(edge.source))
    }
    visit(targetNodeId)
  }
  const definitionNodes = nodes.value.filter((node) => included.has(node.id))
  const outputNode = targetNodeId
    ? definitionNodes.find((node) => node.id === targetNodeId)
    : [...definitionNodes].reverse().find((node) => !node.data?.disabled)
  const hasExplicitOutputs = definitionNodes.some((node) => node.data?.workflowOutputPorts !== undefined)
  const outputDefinitions = hasExplicitOutputs
    ? definitionNodes.flatMap((node) => {
        const data = node.data
        return (data?.workflowOutputPorts ?? []).map((portName) => {
          const port = data?.outputPorts?.find((item) => item.name === portName)
          return {
            name: data?.outputAliases?.[portName]?.trim() || `${node.id}_${portName}`,
            data_type: port?.dataType ?? 'Artifact',
            source_node_id: node.id,
            source_port: portName,
          }
        })
      })
    : outputNode
      ? [
          {
            name: 'result',
            data_type: outputNode.data?.outputPorts?.[0]?.dataType ?? 'Artifact',
            source_node_id: outputNode.id,
            source_port: outputNode.data?.outputPorts?.[0]?.name ?? 'output',
          },
        ]
      : []
  return {
    workflow_id: isNewWorkflow.value ? newWorkflowId : String(route.params.workflowId ?? newWorkflowId),
    version: Math.max(1, currentVersion.value + 1),
    name: workflowName.value,
    description: '由 Vue Flow 编辑器创建的 Workflow',
    project_id: projectId.value,
    inputs: [],
    nodes: definitionNodes.map((node) => {
      const data: WorkflowNodeData = node.data ?? { tool: '', label: node.id, category: '空间分析', params: {} }
      return {
        id: node.id,
        node_type: data.nodeType ?? 'tool',
        tool_name: data.tool,
        tool_version: data.toolVersion ?? 'v1',
        workflow_id: data.workflowId,
        workflow_version: data.workflowVersion,
        label: data.label,
        position: node.position,
        inputs: data.inputs ?? {},
        data_ref: data.dataRef ?? {},
        params: data.params,
        output_aliases: data.outputAliases ?? {},
        retry_policy: { max_attempts: 1, backoff_seconds: [], retryable_errors: [] },
        continue_on_error: false,
        metadata: {
          disabled: Boolean(data.disabled),
          workflow_input_ports: data.workflowInputPorts,
          workflow_output_ports: data.workflowOutputPortDefinitions,
          output_layers: data.outputLayers,
          data_ref: data.dataRef,
        },
      }
    }),
    edges: edges.value
      .filter((edge) => included.has(edge.source) && included.has(edge.target))
      .map((edge) => ({
        id: edge.id,
        source_node_id: edge.source,
        source_port: edge.sourceHandle ?? 'output',
        target_node_id: edge.target,
        target_port: edge.targetHandle ?? 'input',
        metadata: { disabled: Boolean(edge.data?.disabled) },
      })),
    outputs: outputDefinitions,
    metadata: {
      source: 'vue-flow',
      visibility: 'private',
      is_template: false,
      output_mode: hasExplicitOutputs ? 'explicit' : 'default',
    },
    created_by: 'system',
    source_type: 'manual',
  }
}
const save = async (): Promise<void> => {
  error.value = ''
  if (nodeConfigDirty.value && !saveNodeDraft()) return
  if (isApiMode()) {
    saving.value = true
    try {
      const definition = buildDefinition()
      if (!definition.project_id) throw new Error('未选择项目，无法保存工作流')
      const result = await saveWorkflow(definition)
      currentVersion.value = result.version
      hasSavedVersion.value = true
      markBaseline()
      log.value.unshift(`${new Date().toLocaleTimeString()}　工作流版本已保存到服务端`)
      if (isNewWorkflow.value) {
        await router.replace({ path: `/workflows/${result.workflow_id}/edit`, query: { returnTo: returnPath.value } })
      }
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : '工作流保存失败'
      error.value = message
      log.value.unshift(`${new Date().toLocaleTimeString()}　保存失败：${message}`)
    } finally {
      saving.value = false
    }
  } else {
    localStorage.setItem('qcopilot-workflow', JSON.stringify({ nodes: nodes.value, edges: edges.value }))
    hasSavedVersion.value = true
    markBaseline()
    log.value.unshift(`${new Date().toLocaleTimeString()}　本地草稿已保存`)
  }
}
const run = async (targetNodeId?: string): Promise<void> => {
  error.value = ''
  if (nodeConfigDirty.value && !saveNodeDraft()) return
  running.value = true
  try {
    if (isApiMode()) {
      const definition = buildDefinition(targetNodeId)
      if (!definition.project_id) throw new Error('未选择项目，无法执行工作流')
      const result = await executeWorkflow(definition, true)
      log.value.unshift(
        `${new Date().toLocaleTimeString()}　${targetNodeId ? '执行到节点' : 'Workflow'} ${result.status}，Artifact ${Object.keys(result.artifacts).length} 个`,
      )
    } else {
      log.value.unshift(`${new Date().toLocaleTimeString()}　开始本地演示执行`)
      await new Promise((resolve) => window.setTimeout(resolve, 1000))
      log.value.unshift(`${new Date().toLocaleTimeString()}　本地演示执行完成`)
    }
  } catch (reason) {
    const message = reason instanceof Error ? reason.message : '工作流执行失败'
    error.value = message
    log.value.unshift(`${new Date().toLocaleTimeString()}　执行失败：${message}`)
  } finally {
    running.value = false
  }
}
const removeSelected = (): void => {
  const ids = new Set(selectedNodes.value.length ? selectedNodeIds.value : selectedNode.value ? [selectedNode.value.id] : [])
  if (!ids.size) return
  checkpoint()
  nodes.value = nodes.value.filter((node) => !ids.has(node.id))
  edges.value = edges.value.filter((edge) => !ids.has(edge.source) && !ids.has(edge.target))
  selectedNode.value = null
  showUndo(`${ids.size} 个节点已删除`)
}
const showUndo = (message: string): void => {
  undoNotice.value = message
  if (undoNoticeTimer) window.clearTimeout(undoNoticeTimer)
  undoNoticeTimer = window.setTimeout(() => (undoNotice.value = ''), 5000)
}
const selectOnly = (nodeId: string): void => {
  nodes.value = nodes.value.map((node) => ({ ...node, selected: node.id === nodeId }))
  selectedNode.value = nodes.value.find((node) => node.id === nodeId) ?? null
}
const openContextMenu = (request: WorkflowContextRequest): void => {
  if (request.nodeId) {
    edges.value = edges.value.map((edge) => ({ ...edge, selected: false }))
    if (!selectedNodeIds.value.includes(request.nodeId)) selectOnly(request.nodeId)
  }
  if (request.edgeId) {
    nodes.value = nodes.value.map((node) => ({ ...node, selected: false }))
    selectedNode.value = null
    edges.value = edges.value.map((edge) => ({ ...edge, selected: edge.id === request.edgeId }))
  }
  contextMenu.value = { ...request, visible: true }
}
const closeContextMenu = (): void => {
  contextMenu.value.visible = false
}
const copySelection = async (): Promise<void> => {
  const selection = selectedNodes.value.length ? selectedNodes.value : selectedNode.value ? [selectedNode.value] : []
  await clipboard.copy(selection, edges.value)
  clipboardReady.value = selection.length > 0
}
const pasteAt = async (position = contextMenu.value.flowPosition): Promise<void> => {
  const pasted = await clipboard.paste(position)
  if (!pasted) return
  checkpoint()
  nodes.value = [...nodes.value.map((node) => ({ ...node, selected: false })), ...pasted.nodes]
  edges.value = [...edges.value.map((edge) => ({ ...edge, selected: false })), ...pasted.edges]
  selectedNode.value = pasted.nodes[0] ?? null
}
const duplicateSelection = async (): Promise<void> => {
  await copySelection()
  const source = selectedNodes.value[0] ?? selectedNode.value
  await pasteAt(source ? { x: source.position.x + 36, y: source.position.y + 36 } : contextMenu.value.flowPosition)
}
const toggleSelectedNodes = (): void => {
  const ids = new Set(selectedNodeIds.value.length ? selectedNodeIds.value : selectedNode.value ? [selectedNode.value.id] : [])
  if (!ids.size) return
  checkpoint()
  const disable = [...ids].some((id) => !nodes.value.find((node) => node.id === id)?.data?.disabled)
  nodes.value = nodes.value.map((node) => (ids.has(node.id) ? { ...node, data: { ...node.data!, disabled: disable } } : node))
  selectedNode.value = selectedNode.value ? (nodes.value.find((node) => node.id === selectedNode.value?.id) ?? null) : null
}
const disconnectSelection = (direction: 'input' | 'output'): void => {
  const ids = new Set(selectedNodeIds.value.length ? selectedNodeIds.value : selectedNode.value ? [selectedNode.value.id] : [])
  if (!ids.size) return
  checkpoint()
  edges.value = edges.value.filter((edge) => (direction === 'input' ? !ids.has(edge.target) : !ids.has(edge.source)))
}
const toggleContextEdge = (): void => {
  const edgeId = contextMenu.value.edgeId ?? selectedEdges.value[0]?.id
  if (!edgeId) return
  checkpoint()
  edges.value = edges.value.map((edge) => {
    if (edge.id !== edgeId) return edge
    const disabled = !edge.data?.disabled
    return {
      ...edge,
      animated: !disabled,
      data: { ...edge.data, disabled },
      style: {
        stroke: 'var(--q-primary-hover)',
        strokeWidth: 2,
        strokeDasharray: disabled ? '6 5' : undefined,
        opacity: disabled ? 0.42 : 1,
      },
    }
  })
}
const deleteContextEdge = (): void => {
  const edgeId = contextMenu.value.edgeId ?? selectedEdges.value[0]?.id
  if (!edgeId) return
  checkpoint()
  edges.value = edges.value.filter((edge) => edge.id !== edgeId)
  showUndo('连接已删除')
}
const tidyNodes = (): void => {
  if (!nodes.value.length) return
  checkpoint()
  const activeEdges = edges.value.filter((edge) => !edge.data?.disabled)
  const levelById = new Map<string, number>()
  const resolveLevel = (id: string, visiting = new Set<string>()): number => {
    if (levelById.has(id)) return levelById.get(id)!
    if (visiting.has(id)) return 0
    visiting.add(id)
    const parents = activeEdges.filter((edge) => edge.target === id).map((edge) => edge.source)
    const level = parents.length ? Math.max(...parents.map((parent) => resolveLevel(parent, visiting))) + 1 : 0
    levelById.set(id, level)
    return level
  }
  nodes.value.forEach((node) => resolveLevel(node.id))
  const rowByLevel = new Map<number, number>()
  nodes.value = nodes.value.map((node) => {
    const level = levelById.get(node.id) ?? 0
    const row = rowByLevel.get(level) ?? 0
    rowByLevel.set(level, row + 1)
    return { ...node, position: { x: 90 + level * 290, y: 80 + row * 128 } }
  })
  window.setTimeout(() => canvasRef.value?.fitView(), 0)
}
const clearSelection = (): void => {
  nodes.value = nodes.value.map((node) => ({ ...node, selected: false }))
  edges.value = edges.value.map((edge) => ({ ...edge, selected: false }))
  selectedNode.value = null
}
const selectAllNodes = (): void => {
  nodes.value = nodes.value.map((node) => ({ ...node, selected: true }))
  selectedNode.value = nodes.value[0] ?? null
}
const handleCommand = async (command: WorkflowCommand): Promise<void> => {
  const contextNode = contextMenu.value.nodeId ? nodes.value.find((node) => node.id === contextMenu.value.nodeId) : selectedNode.value
  if (command === 'open-node' && contextNode) selectedNode.value = contextNode
  else if (command === 'execute-node' && contextNode) await run(contextNode.id)
  else if (command === 'rename-node' && contextNode) {
    const label = window.prompt('请输入节点名称', contextNode.data?.label ?? contextNode.id)?.trim()
    if (label && label !== contextNode.data?.label) updateNode({ ...contextNode, data: { ...contextNode.data!, label } })
  } else if (command === 'toggle-node') toggleSelectedNodes()
  else if (command === 'copy') await copySelection()
  else if (command === 'cut') {
    await copySelection()
    removeSelected()
  } else if (command === 'paste') await pasteAt()
  else if (command === 'duplicate') await duplicateSelection()
  else if (command === 'disconnect-input') disconnectSelection('input')
  else if (command === 'disconnect-output') disconnectSelection('output')
  else if (command === 'delete') removeSelected()
  else if (command === 'toggle-edge') toggleContextEdge()
  else if (command === 'delete-edge') deleteContextEdge()
  else if (command === 'select-all') selectAllNodes()
  else if (command === 'clear-selection') clearSelection()
  else if (command === 'tidy') tidyNodes()
  else if (command === 'fit-view') canvasRef.value?.fitView()
  else if (command === 'undo') undo()
  else if (command === 'redo') redo()
}
const handleEditorKeydown = (event: KeyboardEvent): void => {
  const target = event.target as HTMLElement
  if (target.matches('input, textarea, select') || target.isContentEditable) return
  const commandKey = event.ctrlKey || event.metaKey
  if (commandKey && event.key.toLowerCase() === 'z') {
    event.preventDefault()
    event.shiftKey ? redo() : undo()
  } else if (commandKey && event.key.toLowerCase() === 'y') {
    event.preventDefault()
    redo()
  } else if (commandKey && event.key.toLowerCase() === 'c' && selectedNode.value) {
    event.preventDefault()
    void copySelection()
  } else if (commandKey && event.key.toLowerCase() === 'x' && selectedNode.value) {
    event.preventDefault()
    void copySelection().then(removeSelected)
  } else if (commandKey && event.key.toLowerCase() === 'v') {
    event.preventDefault()
    void pasteAt({ x: 170, y: 120 })
  } else if (commandKey && event.key.toLowerCase() === 'd' && selectedNode.value) {
    event.preventDefault()
    void duplicateSelection()
  } else if (commandKey && event.key.toLowerCase() === 'a') {
    event.preventDefault()
    selectAllNodes()
  } else if ((event.key === 'Delete' || event.key === 'Backspace') && (selectedNode.value || selectedEdges.value.length)) {
    event.preventDefault()
    selectedEdges.value.length && !selectedNode.value ? deleteContextEdge() : removeSelected()
  } else if (event.key === 'Escape') clearSelection()
  else if (event.key.toLowerCase() === 'f') canvasRef.value?.fitView()
}
onMounted(async () => {
  loading.value = true
  try {
    if (!projectStore.loaded) await projectStore.loadProjects()
    const currentProjectId = projectId.value
    if (currentProjectId) await store.load(currentProjectId)
    if (currentProjectId) await layerStore.load(currentProjectId)
    const handoffKey = String(route.query.handoff ?? '')
    const handoffRaw = handoffKey ? sessionStorage.getItem(handoffKey) : null
    if (handoffRaw) {
      sessionStorage.removeItem(handoffKey)
      if (!loadHandoff(handoffRaw)) createInitial()
    } else if (isApiMode() && route.params.workflowId && !isNewWorkflow.value) {
      const detail = await getWorkflowDetail(String(route.params.workflowId))
      const detailOutputs = (detail.outputs ?? []) as Array<Record<string, unknown>>
      const detailMetadata = (detail.metadata ?? {}) as Record<string, unknown>
      const hasExplicitOutputMode = detailMetadata.output_mode === 'explicit'
      currentVersion.value = detail.version
      if (detail.project_id !== currentProjectId) {
        throw new Error('工作流不属于当前项目，已阻止加载')
      }
      nodes.value = (detail.nodes as Array<Record<string, unknown>>).map((item, index) => {
        const nodeId = String(item.id ?? `node-${index + 1}`)
        const toolName = String(item.tool_name ?? '')
        const toolVersion = String(item.tool_version ?? 'v1')
        const contract = store.nodeLibrary.find(
          (candidate) => candidate.tool === toolName && (candidate.toolVersion ?? 'v1') === toolVersion,
        )
        const data: WorkflowNodeData = {
          ...contract,
          tool: toolName,
          label: String(item.label ?? item.tool_name ?? item.id ?? `节点 ${index + 1}`),
          category: contract?.category ?? '空间分析',
          params: (item.params as Record<string, unknown>) ?? {},
          inputs: (item.inputs as Record<string, unknown>) ?? {},
          toolVersion,
          disabled: Boolean((item.metadata as Record<string, unknown> | undefined)?.disabled),
          outputAliases: (item.output_aliases as Record<string, string>) ?? {},
          nodeType: (item.node_type as WorkflowNodeData['nodeType']) ?? (toolName.startsWith('workflow:') ? 'subworkflow' : 'tool'),
          workflowId: item.workflow_id ? String(item.workflow_id) : undefined,
          workflowVersion: item.workflow_version ? Number(item.workflow_version) : undefined,
          workflowInputPorts:
            ((item.metadata as Record<string, unknown> | undefined)?.workflow_input_ports as WorkflowNodeData['workflowInputPorts']) ?? [],
          workflowOutputPortDefinitions:
            ((item.metadata as Record<string, unknown> | undefined)
              ?.workflow_output_ports as WorkflowNodeData['workflowOutputPortDefinitions']) ?? [],
          dataRef:
            (item.data_ref as WorkflowNodeData['dataRef']) ??
            ((item.metadata as Record<string, unknown> | undefined)?.data_ref as WorkflowNodeData['dataRef']) ??
            undefined,
          outputLayers: ((item.metadata as Record<string, unknown> | undefined)?.output_layers as WorkflowNodeData['outputLayers']) ?? {},
        }
        if (data.nodeType === 'subworkflow') {
          data.inputPorts = data.workflowInputPorts
          data.outputPorts = data.workflowOutputPortDefinitions
        }
        if (hasExplicitOutputMode) {
          data.workflowOutputPorts = detailOutputs
            .filter((output) => String(output.source_node_id ?? '') === nodeId)
            .map((output) => String(output.source_port ?? 'output'))
        }
        return {
          id: nodeId,
          type: 'default',
          position: (item.position as { x: number; y: number }) ?? {
            x: 80 + (index % 3) * 245,
            y: 85 + Math.floor(index / 3) * 190,
          },
          data,
        }
      })
      edges.value = (detail.edges as Array<Record<string, unknown>>).map((item, index) => ({
        id: String(item.id ?? `edge-${index}`),
        source: String(item.source_node_id ?? ''),
        target: String(item.target_node_id ?? ''),
        sourceHandle: String(item.source_port ?? 'output'),
        targetHandle: String(item.target_port ?? 'input'),
        animated: !(item.metadata as Record<string, unknown> | undefined)?.disabled,
        data: { disabled: Boolean((item.metadata as Record<string, unknown> | undefined)?.disabled) },
        style: {
          stroke: 'var(--q-primary-hover)',
          strokeWidth: 2,
          strokeDasharray: (item.metadata as Record<string, unknown> | undefined)?.disabled ? '6 5' : undefined,
          opacity: (item.metadata as Record<string, unknown> | undefined)?.disabled ? 0.42 : 1,
        },
      }))
      hasSavedVersion.value = true
    } else if (isApiMode() && isNewWorkflow.value) {
      createInitial()
    } else if (!isApiMode()) {
      const savedWorkflow = localStorage.getItem('qcopilot-workflow')
      if (savedWorkflow) {
        const parsed = JSON.parse(savedWorkflow) as { nodes: Node<WorkflowNodeData>[]; edges: Edge[] }
        nodes.value = parsed.nodes
        edges.value = parsed.edges
        hasSavedVersion.value = true
      } else createInitial()
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '工作流加载失败'
    if (!nodes.value.length) createInitial()
  } finally {
    markBaseline()
    history.clear()
    clipboardReady.value = Boolean(await clipboard.read())
    initialized.value = true
    loading.value = false
  }
})
onMounted(() => window.addEventListener('keydown', handleEditorKeydown))
const beforeUnload = (event: BeforeUnloadEvent): void => {
  if (dirty.value || nodeConfigDirty.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', beforeUnload)
  window.removeEventListener('keydown', handleEditorKeydown)
  if (undoNoticeTimer) window.clearTimeout(undoNoticeTimer)
})
onBeforeRouteLeave(() => {
  if (nodeConfigDirty.value) {
    configGuardMode.value = 'leave'
    configGuardVisible.value = true
    return new Promise<boolean>((resolve) => {
      pendingLeaveResolver = resolve
    })
  }
  if (!dirty.value || window.confirm('工作流存在未保存修改，确定离开吗？')) return true
  return false
})
const goBack = (): void => {
  const historyReturnPath = normalizeReturnPath(typeof window === 'undefined' ? null : window.history.state?.back)
  if (historyReturnPath === returnPath.value) {
    router.back()
    return
  }
  void router.push(returnPath.value)
}
const autosaveDraft = async (): Promise<void> => {
  if (!isApiMode() || !handoffDraftId.value || !dirty.value || saving.value) return
  try {
    const result = await updateWorkflowDraft(handoffDraftId.value, buildDefinition(), handoffRevision.value)
    handoffRevision.value = result.revision
    markBaseline()
    log.value.unshift(`${new Date().toLocaleTimeString()}　草稿已自动保存`)
  } catch (reason) {
    const message = reason instanceof Error ? reason.message : '草稿自动保存失败'
    error.value = message
  }
}
watch(dirty, (value) => {
  if (!value || !handoffDraftId.value) return
  if (draftAutosaveTimer) window.clearTimeout(draftAutosaveTimer)
  draftAutosaveTimer = window.setTimeout(() => {
    void autosaveDraft()
  }, 1400)
})
onBeforeUnmount(() => {
  if (draftAutosaveTimer) window.clearTimeout(draftAutosaveTimer)
})
</script>

<template>
  <div class="editor-shell">
    <AppHeader />
    <div class="editor-toolbar">
      <button type="button" @click="goBack"><ArrowLeftOutlined /> {{ returnLabel }}</button><strong>{{ workflowName }}</strong
      ><span class="edited">{{ loading ? '正在加载' : dirty ? '未保存修改' : hasSavedVersion ? '服务端版本已保存' : '尚未保存' }}</span
      ><span class="toolbar-spacer" /><a-button size="small" type="primary" :loading="saving" :disabled="saveDisabled" @click="save"
        ><SaveOutlined />{{ saving ? '保存中' : '保存版本' }}</a-button
      ><a-button size="small" :disabled="!history.canUndo.value" title="撤销 (Ctrl+Z)" @click="undo"><UndoOutlined /></a-button
      ><a-button size="small" :disabled="!history.canRedo.value" title="重做 (Ctrl+Shift+Z)" @click="redo"><RedoOutlined /></a-button
      ><a-button size="small" :loading="running" @click="run()"><PlayCircleOutlined />{{ running ? '运行中' : '运行' }}</a-button
      ><a-button size="small" danger :disabled="!selectedNode" @click="removeSelected"><DeleteOutlined />删除节点</a-button>
    </div>
    <a-alert v-if="error" class="editor-error" type="error" :message="error" show-icon closable @close="error = ''" />
    <div class="editor-body" :class="{ 'config-open': selectedNode }">
      <NodePalette :nodes="store.nodeLibrary" :layers="layerStore.layers" @add="addNode" @add-layer="addLayer" /><WorkflowCanvas
        ref="canvasRef"
        :nodes="nodes"
        :edges="edges"
        @update:nodes="nodes = $event"
        @update:edges="edges = $event"
        @select="selectNode"
        @open="selectNode"
        @drop="dropNode"
        @drop-layer="dropLayer"
        @context="openContextMenu"
        @checkpoint="checkpoint"
      /><NodeConfigPanel
        ref="configPanelRef"
        :node="selectedNode"
        :default-output="selectedNode?.id === defaultOutputNodeId"
        @update="updateNode"
        @dirty-change="nodeConfigDirty = $event"
      />
    </div>
    <WorkflowContextMenu
      :visible="contextMenu.visible"
      :x="contextMenu.x"
      :y="contextMenu.y"
      :target="contextMenu.target"
      :node-disabled="Boolean(selectedNode?.data?.disabled)"
      :selection-count="selectedNodeIds.length"
      :can-paste="clipboardReady"
      :can-undo="history.canUndo.value"
      :can-redo="history.canRedo.value"
      @close="closeContextMenu"
      @command="handleCommand"
    />
    <div v-if="undoNotice" class="undo-notice" role="status">
      <span>{{ undoNotice }}</span
      ><button type="button" @click="undoFromNotice">撤销</button>
    </div>
    <div v-if="configGuardVisible" class="config-guard-backdrop" role="presentation" @click.self="closeConfigGuard">
      <section class="config-guard" role="dialog" aria-modal="true" aria-labelledby="config-guard-title">
        <h3 id="config-guard-title">节点配置尚未保存</h3>
        <p>
          {{
            configGuardMode === 'leave' ? '离开当前工作流前，需要处理当前节点的未保存配置。' : '切换节点前，需要处理当前节点的未保存配置。'
          }}
        </p>
        <div class="config-guard-actions">
          <a-button size="small" @click="finishConfigGuard('continue')">继续编辑</a-button>
          <a-button size="small" @click="finishConfigGuard('discard')">放弃修改</a-button>
          <a-button size="small" type="primary" @click="finishConfigGuard('save')">保存配置</a-button>
        </div>
      </section>
    </div>
    <div class="editor-log">
      <strong>执行日志</strong><span v-for="item in log.slice(0, 3)" :key="item">{{ item }}</span>
    </div>
    <StatusBar />
  </div>
</template>

<style scoped lang="scss">
.editor-shell {
  position: relative;
  width: 100%;
  height: 100%;
  background: var(--q-bg-canvas);
}
.editor-error {
  position: absolute;
  z-index: 10;
  top: calc(var(--q-header-height) + 56px);
  right: 16px;
  left: 16px;
}
.editor-toolbar {
  display: flex;
  height: 48px;
  align-items: center;
  gap: 12px;
  padding: 0 15px;
  border-bottom: 1px solid var(--q-border);
  background: var(--q-bg-surface);
}
.editor-toolbar > button {
  display: flex;
  align-items: center;
  gap: 6px;
  border: 0;
  color: var(--q-text-secondary);
  background: transparent;
  cursor: pointer;
}
.editor-toolbar strong {
  color: var(--q-text-primary);
  font-size: 14px;
}
.edited {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.toolbar-spacer {
  flex: 1;
}
.editor-body {
  display: grid;
  height: calc(100% - var(--q-header-height) - 48px - var(--q-status-height) - 38px);
  min-height: 350px;
  grid-template-columns: 224px minmax(0, 1fr) 320px;
}
@media (max-width: 1280px) {
  .editor-body {
    grid-template-columns: 200px minmax(0, 1fr) 288px;
  }
}
@media (max-width: 900px) {
  .editor-body {
    position: relative;
    grid-template-columns: 176px minmax(0, 1fr);
  }
  .editor-body .node-config {
    display: none;
  }
  .editor-body.config-open .node-config {
    position: absolute;
    z-index: 5;
    top: 0;
    right: 0;
    bottom: 0;
    display: block;
    width: min(288px, 82vw);
    box-shadow: var(--q-shadow-lg);
  }
}
@media (max-width: 640px) {
  .editor-toolbar {
    gap: 8px;
    padding: 0 10px;
  }
  .editor-toolbar .ant-btn-dangerous {
    display: none;
  }
  .editor-body {
    grid-template-columns: 156px minmax(0, 1fr);
  }
}
.editor-log {
  display: flex;
  height: 38px;
  align-items: center;
  gap: 20px;
  padding: 0 18px;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-secondary);
  background: var(--q-bg-surface-raised);
  font-size: var(--q-meta-size);
}
.editor-log strong {
  color: var(--q-text-primary);
  font-size: var(--q-meta-size);
}
.editor-log span {
  white-space: nowrap;
}
.undo-notice {
  position: fixed;
  z-index: 2200;
  right: 24px;
  bottom: calc(var(--q-status-height) + 54px);
  display: flex;
  align-items: center;
  gap: 18px;
  padding: 10px 13px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface-raised);
  box-shadow: var(--q-shadow-lg);
  font-size: 12px;
}
.undo-notice button {
  padding: 0;
  border: 0;
  color: var(--q-primary-hover);
  background: transparent;
  cursor: pointer;
}
.config-guard-backdrop {
  position: fixed;
  z-index: 2400;
  inset: 0;
  display: grid;
  place-items: center;
  background: color-mix(in srgb, var(--q-overlay) 48%, transparent);
}
.config-guard {
  width: min(420px, calc(100vw - 32px));
  padding: 22px;
  border: 1px solid var(--q-border);
  border-radius: 10px;
  background: var(--q-bg-surface-raised);
  box-shadow: var(--q-shadow-lg);
}
.config-guard h3 {
  margin: 0;
  color: var(--q-text-primary);
  font-size: 16px;
}
.config-guard p {
  margin: 12px 0 20px;
  color: var(--q-text-secondary);
  font-size: 13px;
  line-height: 1.6;
}
.config-guard-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
