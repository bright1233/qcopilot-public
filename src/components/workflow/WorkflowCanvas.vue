<script setup lang="ts">
import { computed, ref } from 'vue'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import { MiniMap } from '@vue-flow/minimap'
import {
  Handle,
  Position,
  VueFlow,
  useVueFlow,
  type Connection,
  type Edge,
  type EdgeChange,
  type EdgeMouseEvent,
  type Node,
  type NodeChange,
  type NodeDragEvent,
} from '@vue-flow/core'
import type { LayerItem, WorkflowNodeData } from '@/types'
import type { WorkflowContextTarget } from './WorkflowContextMenu.vue'

export interface WorkflowContextRequest {
  target: WorkflowContextTarget
  x: number
  y: number
  flowPosition: { x: number; y: number }
  nodeId?: string
  edgeId?: string
}

const props = defineProps<{ nodes: Node<WorkflowNodeData>[]; edges: Edge[] }>()
const emit = defineEmits<{
  'update:nodes': [nodes: Node<WorkflowNodeData>[]]
  'update:edges': [edges: Edge[]]
  select: [node: Node<WorkflowNodeData> | null]
  open: [node: Node<WorkflowNodeData>]
  drop: [tool: WorkflowNodeData, position: { x: number; y: number }]
  'drop-layer': [layer: LayerItem, position: { x: number; y: number }]
  context: [request: WorkflowContextRequest]
  checkpoint: []
  'delete-selection': []
}>()
const canvas = ref<HTMLDivElement | null>(null)
const { project, addEdges, fitView } = useVueFlow()

const edgeStyle = (disabled = false): Edge['style'] => ({
  stroke: 'var(--q-primary-hover)',
  strokeWidth: 2,
  strokeDasharray: disabled ? '6 5' : undefined,
  opacity: disabled ? 0.42 : 1,
})
const onConnect = (connection: Connection): void => {
  if (!connection.source || !connection.target || connection.source === connection.target) return
  if (props.edges.some((edge) => edge.source === connection.source && edge.target === connection.target)) return
  emit('checkpoint')
  const edge: Edge = {
    id: `edge_${connection.source}_${connection.target}_${Date.now()}`,
    source: connection.source,
    target: connection.target,
    sourceHandle: connection.sourceHandle ?? 'output',
    targetHandle: connection.targetHandle ?? 'input',
    animated: true,
    data: { disabled: false },
    style: edgeStyle(),
  }
  addEdges([edge])
  emit('update:edges', [...props.edges, edge])
}
const onNodesChange = (changes: NodeChange[]): void => {
  let nextNodes = [...props.nodes]
  if (changes.some((change) => change.type === 'remove' || change.type === 'add')) emit('checkpoint')
  for (const change of changes) {
    if (change.type === 'remove') nextNodes = nextNodes.filter((node) => node.id !== change.id)
    else if (change.type === 'add') nextNodes.push(change.item as unknown as Node<WorkflowNodeData>)
    else if (change.type === 'position' && change.position)
      nextNodes = nextNodes.map((node) => (node.id === change.id ? { ...node, position: change.position! } : node))
    else if (change.type === 'select')
      nextNodes = nextNodes.map((node) => (node.id === change.id ? { ...node, selected: change.selected } : node))
  }
  emit('update:nodes', nextNodes)
}
const onEdgesChange = (changes: EdgeChange[]): void => {
  let nextEdges = [...props.edges]
  if (changes.some((change) => change.type === 'remove' || change.type === 'add')) emit('checkpoint')
  for (const change of changes) {
    if (change.type === 'remove') nextEdges = nextEdges.filter((edge) => edge.id !== change.id)
    else if (change.type === 'add') nextEdges.push(change.item as unknown as Edge)
    else if (change.type === 'select')
      nextEdges = nextEdges.map((edge) => (edge.id === change.id ? { ...edge, selected: change.selected } : edge))
  }
  emit('update:edges', nextEdges)
}
const onNodeDragStart = (): void => emit('checkpoint')
const onNodeDragStop = ({ nodes }: NodeDragEvent): void => {
  const positions = new Map(nodes.map((node) => [node.id, node.position]))
  emit(
    'update:nodes',
    props.nodes.map((node) => (positions.has(node.id) ? { ...node, position: positions.get(node.id)! } : node)),
  )
}
const onNodeClick = ({ node }: { node: Node<WorkflowNodeData> }): void => emit('select', node)
const onNodeDoubleClick = ({ node }: { node: Node<WorkflowNodeData> }): void => emit('open', node)
const contextPosition = (event: MouseEvent): { x: number; y: number } => {
  const rect = canvas.value?.getBoundingClientRect()
  return project({ x: event.clientX - (rect?.left ?? 0), y: event.clientY - (rect?.top ?? 0) })
}
const openNodeContextMenu = (event: MouseEvent, nodeId: string): void => {
  event.preventDefault()
  event.stopPropagation()
  emit('context', { target: 'node', x: event.clientX, y: event.clientY, flowPosition: contextPosition(event), nodeId })
}
const openPaneContextMenu = (event: MouseEvent): void => {
  if ((event.target as HTMLElement).closest('.vue-flow__node, .vue-flow__controls, .vue-flow__minimap')) return
  event.preventDefault()
  emit('context', { target: 'pane', x: event.clientX, y: event.clientY, flowPosition: contextPosition(event) })
}
const onKeydown = (event: KeyboardEvent): void => {
  const target = event.target as HTMLElement | null
  if (target?.closest('input, textarea, [contenteditable="true"]')) return
  if (event.key !== 'Delete' && event.key !== 'Backspace') return
  event.preventDefault()
  emit('delete-selection')
}
const onEdgeContextMenu = ({ event, edge }: EdgeMouseEvent): void => {
  if (!('clientX' in event)) return
  event.preventDefault()
  emit('context', {
    target: 'edge',
    x: event.clientX,
    y: event.clientY,
    flowPosition: contextPosition(event as MouseEvent),
    edgeId: edge.id,
  })
}
const onDragOver = (event: DragEvent): void => {
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy'
}
const onDrop = (event: DragEvent): void => {
  event.preventDefault()
  const toolValue = event.dataTransfer?.getData('application/qcopilot-node')
  const layerValue = event.dataTransfer?.getData('application/qcopilot-layer')
  if ((!toolValue && !layerValue) || !canvas.value) return
  emit('checkpoint')
  const rect = canvas.value.getBoundingClientRect()
  const position = project({ x: event.clientX - rect.left, y: event.clientY - rect.top })
  if (layerValue) emit('drop-layer', JSON.parse(layerValue) as LayerItem, position)
  else emit('drop', JSON.parse(toolValue ?? '') as WorkflowNodeData, position)
}
const nodeStyle = computed(() => (category: string) => ({
  '--node-color':
    category === '空间分析'
      ? 'var(--q-node-spatial)'
      : category === '数据输入'
        ? 'var(--q-node-input)'
        : category === '输出'
          ? 'var(--q-node-output)'
          : 'var(--q-node-processing)',
}))
const inputPorts = (data: WorkflowNodeData): Array<{ name: string }> => {
  if (data.nodeType === 'data') return []
  return data.inputPorts?.length ? data.inputPorts : data.workflowInputPorts?.length ? data.workflowInputPorts : [{ name: 'input' }]
}
const outputPorts = (data: WorkflowNodeData): Array<{ name: string }> =>
  data.outputPorts?.length
    ? data.outputPorts
    : data.workflowOutputPortDefinitions?.length
      ? data.workflowOutputPortDefinitions
      : [{ name: 'output' }]
const handlePosition = (index: number, count: number): Record<string, string> => ({
  top: `${((index + 1) / (count + 1)) * 100}%`,
})
defineExpose({ fitView: () => fitView({ padding: 0.18, duration: 280 }) })
</script>

<template>
  <div
    ref="canvas"
    class="workflow-canvas"
    tabindex="0"
    @pointerdown="canvas?.focus()"
    @keydown="onKeydown"
    @dragover="onDragOver"
    @drop="onDrop"
    @contextmenu="openPaneContextMenu"
  >
    <VueFlow
      :nodes="nodes"
      :edges="edges"
      :fit-view-on-init="true"
      :min-zoom="0.3"
      :max-zoom="1.8"
      :default-edge-options="{ type: 'smoothstep' }"
      :multi-selection-key-code="'Control'"
      :delete-key-code="null"
      @connect="onConnect"
      @nodes-change="onNodesChange"
      @edges-change="onEdgesChange"
      @node-drag-start="onNodeDragStart"
      @node-drag-stop="onNodeDragStop"
      @node-click="onNodeClick"
      @node-double-click="onNodeDoubleClick"
      @pane-click="emit('select', null)"
      @edge-context-menu="onEdgeContextMenu"
    >
      <template #node-default="{ data, id, selected }">
        <div
          class="custom-node"
          :class="{
            selected,
            disabled: data.disabled,
            'subworkflow-node': data.nodeType === 'subworkflow',
            'data-node': data.nodeType === 'data',
          }"
          :style="nodeStyle(data.category ?? '')"
          @contextmenu="openNodeContextMenu($event, id)"
        >
          <Handle
            v-for="(port, index) in inputPorts(data)"
            :id="port.name"
            :key="`in-${port.name}`"
            type="target"
            :position="Position.Left"
            :style="handlePosition(index, inputPorts(data).length)"
          />
          <span class="node-dot">{{ data.nodeType === 'subworkflow' ? '◈' : data.nodeType === 'data' ? '▣' : '✦' }}</span>
          <div class="node-copy">
            <strong>{{ data.label }}</strong
            ><small>{{ data.nodeType === 'subworkflow' ? `分析模型 v${data.workflowVersion ?? 1}` : data.category }}</small>
          </div>
          <span v-if="data.disabled" class="disabled-badge">已停用</span>
          <Handle
            v-for="(port, index) in outputPorts(data)"
            :id="port.name"
            :key="`out-${port.name}`"
            type="source"
            :position="Position.Right"
            :style="handlePosition(index, outputPorts(data).length)"
          />
        </div>
      </template>
      <Background pattern-color="var(--q-workflow-grid-dot)" :gap="22" :size="1" />
      <Controls position="bottom-left" />
      <MiniMap position="bottom-right" pannable zoomable />
    </VueFlow>
  </div>
</template>

<style lang="scss">
@import '@vue-flow/core/dist/style.css';
@import '@vue-flow/core/dist/theme-default.css';
@import '@vue-flow/controls/dist/style.css';
@import '@vue-flow/minimap/dist/style.css';
.workflow-canvas {
  width: 100%;
  height: 100%;
  background: var(--q-workflow-canvas-bg);
}
.workflow-canvas .vue-flow {
  background: transparent;
}
.workflow-canvas .vue-flow__background {
  opacity: 0.8;
}
.workflow-canvas .vue-flow__node-default {
  padding: 0;
  border: 0;
  background: transparent;
  box-shadow: none;
}
.workflow-canvas .vue-flow__controls {
  overflow: hidden;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  box-shadow: var(--q-shadow-sm);
}
.workflow-canvas .vue-flow__controls-button {
  border-color: var(--q-border);
  color: var(--q-text-secondary);
  background: var(--q-workflow-control-bg);
}
.workflow-canvas .vue-flow__controls-button:hover {
  color: var(--q-primary-hover);
  background: var(--q-control-hover);
}
.workflow-canvas .vue-flow__controls-button svg {
  fill: currentColor;
}
.workflow-canvas .vue-flow__minimap {
  border: 1px solid var(--q-border);
  border-radius: 8px;
  background: var(--q-workflow-minimap-bg);
  box-shadow: var(--q-shadow-sm);
}
.workflow-canvas .vue-flow__minimap-mask {
  fill: var(--q-bg-canvas);
  fill-opacity: 0.82;
}
.workflow-canvas .vue-flow__minimap-node {
  fill: var(--q-workflow-node-border);
  stroke: none;
}
.workflow-canvas .vue-flow__edge.selected .vue-flow__edge-path {
  stroke-width: 3;
}
.custom-node {
  position: relative;
  display: flex;
  width: 224px;
  min-height: 76px;
  align-items: center;
  gap: 11px;
  padding: 13px 15px;
  border: 1px solid color-mix(in srgb, var(--node-color) 58%, var(--q-workflow-node-border));
  border-radius: 11px;
  color: var(--q-workflow-node-text);
  background: linear-gradient(145deg, color-mix(in srgb, var(--node-color) 20%, var(--q-workflow-panel-bg)), var(--q-workflow-node-bg));
  box-shadow: var(--q-shadow-md);
  transition:
    border-color 0.15s ease,
    box-shadow 0.15s ease,
    opacity 0.15s ease;
}
.custom-node.subworkflow-node {
  border-color: var(--q-node-processing);
  background: color-mix(in srgb, var(--q-node-processing) 10%, var(--q-workflow-panel-bg));
}
.custom-node.subworkflow-node .node-dot {
  color: var(--q-node-processing);
}
.custom-node.data-node {
  border-color: color-mix(in srgb, var(--q-node-input) 70%, var(--q-workflow-node-border));
  background: color-mix(in srgb, var(--q-node-input) 12%, var(--q-workflow-node-bg));
}
.custom-node.data-node .node-dot {
  color: var(--q-node-input);
}
.custom-node:hover {
  border-color: var(--node-color);
  box-shadow: var(--q-shadow-lg);
}
.custom-node.selected {
  border-color: var(--q-workflow-node-selected);
  outline: 2px solid color-mix(in srgb, var(--q-workflow-node-selected) 48%, transparent);
  outline-offset: 2px;
  box-shadow: var(--q-shadow-lg);
}
.custom-node.disabled {
  opacity: 0.52;
  filter: saturate(0.45);
}
.node-dot {
  display: grid;
  width: 34px;
  height: 34px;
  flex: 0 0 34px;
  place-items: center;
  border: 1px solid color-mix(in srgb, var(--node-color) 75%, var(--q-workflow-node-text));
  border-radius: 9px;
  color: var(--q-bg-surface);
  background: var(--node-color);
}
.node-copy {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 5px;
}
.custom-node strong {
  overflow: hidden;
  color: var(--q-workflow-node-text);
  font-size: 13px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.custom-node small {
  color: var(--q-workflow-node-meta);
  font-size: var(--q-meta-size);
}
.custom-node .vue-flow__handle {
  width: 10px;
  height: 10px;
  border: 2px solid var(--q-workflow-node-bg);
  background: var(--node-color);
}
.custom-node .vue-flow__handle-left {
  left: -6px;
}
.custom-node .vue-flow__handle-right {
  right: -6px;
}
.disabled-badge {
  position: absolute;
  top: 7px;
  right: 9px;
  color: var(--q-text-muted);
  font-size: 9px;
}
</style>
