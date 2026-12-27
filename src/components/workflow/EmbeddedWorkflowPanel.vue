<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  CheckCircleOutlined,
  PlayCircleOutlined,
  SaveOutlined,
  UndoOutlined,
  RedoOutlined,
  FullscreenOutlined,
} from '@ant-design/icons-vue'
import type { Edge, Node } from '@vue-flow/core'
import NodePalette from './NodePalette.vue'
import WorkflowCanvas, { type WorkflowContextRequest } from './WorkflowCanvas.vue'
import WorkflowContextMenu, { type WorkflowCommand } from './WorkflowContextMenu.vue'
import NodeConfigPanel from './NodeConfigPanel.vue'
import { useWorkflowWorkbenchStore } from '@/stores/workflowWorkbench'
import { useWorkflowHistory } from '@/composables/useWorkflowHistory'
import type { LayerItem, WorkflowNodeData } from '@/types'

const props = defineProps<{ projectId?: string }>()
const emit = defineEmits<{ close: []; fullscreen: [] }>()
const workbench = useWorkflowWorkbenchStore()
const history = useWorkflowHistory()
const configRef = ref<InstanceType<typeof NodeConfigPanel> | null>(null)
const configDirty = ref(false)
const context = ref<WorkflowContextRequest & { visible: boolean }>({
  visible: false,
  target: 'pane',
  x: 0,
  y: 0,
  flowPosition: { x: 80, y: 80 },
})
const canvasRef = ref<InstanceType<typeof WorkflowCanvas> | null>(null)
const savingMessage = ref('')
const riskConfirmVisible = ref(false)
let autosaveTimer: number | undefined
const graphState = workbench as unknown as { nodes: Node<WorkflowNodeData>[]; edges: Edge[]; selectedNodeId: string | null }
const selectedNode = computed(() => graphState.nodes.find((node) => node.id === graphState.selectedNodeId) ?? null)
const selectedNodes = computed(() =>
  graphState.nodes.filter((node) => Boolean((node as Node<WorkflowNodeData> & { selected?: boolean }).selected)),
)
const checkpoint = (): void => history.checkpoint({ nodes: graphState.nodes, edges: graphState.edges })
const updateNodes = (nodes: Node<WorkflowNodeData>[]): void => workbench.setGraph(nodes, graphState.edges)
const updateEdges = (edges: Edge[]): void => workbench.setGraph(graphState.nodes, edges)
const selectNode = (node: Node<WorkflowNodeData> | null): void => workbench.setSelectedNode(node?.id ?? null)
const addNode = (data: WorkflowNodeData): void => {
  checkpoint()
  const node: Node<WorkflowNodeData> = { id: `node-${Date.now()}`, type: 'default', position: { x: 180, y: 180 }, data: { ...data } }
  updateNodes([...workbench.nodes, node])
}
const dropNode = (data: WorkflowNodeData, position: { x: number; y: number }): void =>
  updateNodes([...workbench.nodes, { id: `node-${Date.now()}`, type: 'default', position, data: { ...data } }])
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
const dropLayer = (layer: LayerItem, position: { x: number; y: number }): void => {
  checkpoint()
  const inputNode = createDataNode(layer, position)
  const nextNodes = [...workbench.nodes, inputNode]
  let nextEdges = [...workbench.edges]
  const target = selectedNode.value
  if (target && target.data?.nodeType !== 'data') {
    const targetData = nodeData(target)
    const port = targetData.inputPorts?.find((item) => item.required)?.name ?? targetData.inputPorts?.[0]?.name
    if (port && !nextEdges.some((edge) => edge.target === target.id && edge.targetHandle === port)) {
      nextEdges.push({
        id: `edge_${inputNode.id}_${target.id}_${Date.now()}`,
        source: inputNode.id,
        target: target.id,
        sourceHandle: 'output',
        targetHandle: port,
        animated: true,
        data: { disabled: false },
        style: { stroke: 'var(--q-primary-hover)', strokeWidth: 2 },
      })
    }
  }
  workbench.setGraph(nextNodes, nextEdges)
  workbench.setSelectedNode(inputNode.id)
  savingMessage.value = `已创建数据节点“${layer.name}”`
  window.setTimeout(() => (savingMessage.value = ''), 2400)
}
const applyHistory = (state: { nodes: Node<WorkflowNodeData>[]; edges: Edge[] } | null): void => {
  if (state) workbench.setGraph(state.nodes, state.edges)
}
const undo = (): void => applyHistory(history.undo({ nodes: workbench.nodes, edges: workbench.edges }))
const redo = (): void => applyHistory(history.redo({ nodes: workbench.nodes, edges: workbench.edges }))
const openContext = (request: WorkflowContextRequest): void => {
  context.value = { ...request, visible: true }
}
const removeSelection = (contextNodeId?: string): void => {
  const selectedIds = selectedNodes.value.map((node) => node.id)
  const ids = new Set(
    contextNodeId && !selectedIds.includes(contextNodeId)
      ? [contextNodeId]
      : selectedIds.length
        ? selectedIds
        : selectedNode.value
          ? [selectedNode.value.id]
          : [],
  )
  if (!ids.size) return
  checkpoint()
  updateNodes(workbench.nodes.filter((node) => !ids.has(node.id)))
  updateEdges(workbench.edges.filter((edge) => !ids.has(edge.source) && !ids.has(edge.target)))
  workbench.setSelectedNode(null)
}
const handleCommand = (command: WorkflowCommand): void => {
  const node = context.value.nodeId ? workbench.nodes.find((item) => item.id === context.value.nodeId) : selectedNode.value
  if (command === 'open-node' && node) workbench.setSelectedNode(node.id)
  else if (command === 'delete') removeSelection(context.value.nodeId)
  else if (command === 'rename-node' && node) {
    const label = window.prompt('请输入节点名称', nodeData(node).label)?.trim()
    if (label) {
      checkpoint()
      updateNodes(
        workbench.nodes.map((item) =>
          item.id === node.id ? { ...item, data: { ...nodeData(item), label } } : item,
        ) as Node<WorkflowNodeData>[],
      )
    }
  } else if (command === 'toggle-node' && node) {
    checkpoint()
    updateNodes(
      workbench.nodes.map((item) =>
        item.id === node.id
          ? {
              ...item,
              data: { ...(item.data ?? { tool: '', label: item.id, category: '空间分析', params: {} }), disabled: !item.data?.disabled },
            }
          : item,
      ),
    )
  } else if (command === 'delete-edge' && context.value.edgeId) {
    checkpoint()
    updateEdges(workbench.edges.filter((edge) => edge.id !== context.value.edgeId))
  } else if (command === 'fit-view') canvasRef.value?.fitView()
  else if (command === 'undo') undo()
  else if (command === 'redo') redo()
  context.value.visible = false
}
const saveNode = (): boolean => configRef.value?.saveDraft() ?? true
const save = async (): Promise<void> => {
  try {
    if (configDirty.value && !saveNode()) return
    await workbench.save()
    savingMessage.value = '已保存工作流版本'
    window.setTimeout(() => (savingMessage.value = ''), 2400)
  } catch {
    // The store exposes the actionable error in the panel; avoid an unhandled
    // promise from toolbar click handlers.
  }
}
const run = async (): Promise<void> => {
  try {
    if (configDirty.value && !saveNode()) return
    if (!(await workbench.validate())) return
    if (workbench.validationRequiresConfirmation) {
      riskConfirmVisible.value = true
      return
    }
    await workbench.execute(true)
    savingMessage.value = '工作流执行完成，结果已加入图层树'
    window.setTimeout(() => (savingMessage.value = ''), 3000)
  } catch {
    // The store exposes the actionable error in the panel; avoid an unhandled
    // promise from toolbar click handlers.
  }
}
const confirmRun = async (): Promise<void> => {
  riskConfirmVisible.value = false
  try {
    await workbench.execute(true)
    savingMessage.value = '工作流已确认并开始执行'
    window.setTimeout(() => (savingMessage.value = ''), 3000)
  } catch {
    // The store exposes the actionable error in the panel.
  }
}
const updateNode = (node: Node<WorkflowNodeData>): void => updateNodes(workbench.nodes.map((item) => (item.id === node.id ? node : item)))
const defaultOutput = computed(() => workbench.nodes.at(-1)?.id)
const nodeData = (node: Node<WorkflowNodeData>): WorkflowNodeData =>
  node.data ?? { tool: '', label: node.id, category: '空间分析', params: {} }
onMounted(() => {
  if (!workbench.projectId && props.projectId) workbench.setProjectContext(props.projectId)
  void workbench.loadLibrary()
})
watch(
  () => workbench.dirty,
  (dirty) => {
    if (!dirty) return
    if (autosaveTimer) window.clearTimeout(autosaveTimer)
    autosaveTimer = window.setTimeout(() => {
      void workbench.autosave()
    }, 1400)
  },
)
onBeforeUnmount(() => {
  if (autosaveTimer) window.clearTimeout(autosaveTimer)
  workbench.stopRunEventPolling()
})
</script>

<template>
  <div class="embedded-workflow">
    <div class="embedded-toolbar">
      <div class="embedded-status">
        <strong>{{ workbench.name }}</strong
        ><span :class="{ dirty: workbench.dirty }">{{
          workbench.dirty ? (workbench.draftSaving ? '自动保存中' : '未保存修改') : '已同步'
        }}</span>
      </div>
      <div class="embedded-actions">
        <button type="button" title="撤销" :disabled="!history.canUndo.value" @click="undo"><UndoOutlined /></button>
        <button type="button" title="重做" :disabled="!history.canRedo.value" @click="redo"><RedoOutlined /></button>
        <button type="button" title="保存版本" :disabled="workbench.saving || !workbench.dirty" @click="void save()">
          <SaveOutlined />
        </button>
        <button type="button" title="运行" :disabled="workbench.running" @click="void run()"><PlayCircleOutlined /></button>
        <button type="button" title="全屏编辑" @click="emit('fullscreen')"><FullscreenOutlined /></button>
        <button type="button" title="关闭" @click="emit('close')">×</button>
      </div>
    </div>
    <div class="embedded-body">
      <NodePalette :nodes="workbench.nodeLibrary" @add="addNode" />
      <WorkflowCanvas
        ref="canvasRef"
        :nodes="workbench.nodes"
        :edges="workbench.edges"
        @update:nodes="updateNodes"
        @update:edges="updateEdges"
        @select="selectNode"
        @open="selectNode"
        @drop="dropNode"
        @drop-layer="dropLayer"
        @context="openContext"
        @checkpoint="checkpoint"
        @delete-selection="removeSelection()"
      />
      <NodeConfigPanel
        v-if="selectedNode"
        ref="configRef"
        :node="selectedNode"
        :default-output="selectedNode.id === defaultOutput"
        @update="updateNode"
        @dirty-change="configDirty = $event"
      />
    </div>
    <div v-if="savingMessage" class="embedded-toast"><CheckCircleOutlined /> {{ savingMessage }}</div>
    <div v-if="workbench.error" class="embedded-error">{{ workbench.error }}</div>
    <div v-if="riskConfirmVisible" class="risk-backdrop" role="presentation" @click.self="riskConfirmVisible = false">
      <section class="risk-dialog" role="dialog" aria-modal="true" aria-labelledby="workflow-risk-title">
        <h3 id="workflow-risk-title">确认执行工作流</h3>
        <p>当前工作流包含需要确认的处理步骤，执行后可能生成新的图层或写入项目数据。请确认节点、输入图层和输出范围无误。</p>
        <div class="risk-actions">
          <button type="button" @click="riskConfirmVisible = false">取消</button
          ><button type="button" class="primary" @click="void confirmRun()">确认执行</button>
        </div>
      </section>
    </div>
    <WorkflowContextMenu
      :visible="context.visible"
      :x="context.x"
      :y="context.y"
      :target="context.target"
      :node-disabled="Boolean(selectedNode?.data?.disabled)"
      :selection-count="selectedNodes.length"
      :can-undo="history.canUndo.value"
      :can-redo="history.canRedo.value"
      @close="context.visible = false"
      @command="handleCommand"
    />
  </div>
</template>

<style scoped lang="scss">
.embedded-workflow {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  background: var(--q-workflow-panel-bg);
}
.embedded-toolbar {
  display: flex;
  min-height: 42px;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 8px 0 12px;
  border-bottom: 1px solid var(--q-border);
  background: var(--q-bg-surface);
}
.embedded-status {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 7px;
}
.embedded-status strong {
  overflow: hidden;
  color: var(--q-text-primary);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.embedded-status span {
  padding: 2px 6px;
  border-radius: 9px;
  color: var(--q-success);
  background: var(--q-success-bg);
  font-size: 9px;
  white-space: nowrap;
}
.embedded-status span.dirty {
  color: var(--q-warning);
  background: var(--q-warning-bg);
}
.embedded-actions {
  display: flex;
  flex: 0 0 auto;
  gap: 2px;
}
.embedded-actions button {
  display: grid;
  width: 26px;
  height: 26px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 5px;
  color: var(--q-text-secondary);
  background: transparent;
  cursor: pointer;
}
.embedded-actions button:hover:not(:disabled) {
  color: var(--q-primary-hover);
  background: var(--q-control-hover);
}
.embedded-actions button:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.embedded-body {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1;
}
.embedded-body :deep(.node-palette) {
  width: 148px;
  flex: 0 0 148px;
}
.embedded-body :deep(.node-config) {
  width: min(310px, 42%);
  flex: 0 0 min(310px, 42%);
}
.embedded-toast,
.embedded-error {
  position: absolute;
  right: 14px;
  bottom: 14px;
  z-index: 20;
  padding: 8px 11px;
  border-radius: 6px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface-raised);
  box-shadow: var(--q-shadow-md);
  font-size: 11px;
}
.embedded-toast {
  color: var(--q-success);
}
.embedded-error {
  bottom: 50px;
  color: var(--q-danger);
}
.risk-backdrop {
  position: fixed;
  z-index: 2400;
  inset: 0;
  display: grid;
  place-items: center;
  background: color-mix(in srgb, var(--q-overlay) 46%, transparent);
}
.risk-dialog {
  width: min(420px, calc(100vw - 32px));
  padding: 20px;
  border: 1px solid var(--q-border);
  border-radius: 10px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface-raised);
  box-shadow: var(--q-shadow-lg);
}
.risk-dialog h3 {
  margin: 0;
  font-size: 16px;
}
.risk-dialog p {
  margin: 12px 0 18px;
  color: var(--q-text-secondary);
  font-size: 12px;
  line-height: 1.7;
}
.risk-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.risk-actions button {
  padding: 6px 12px;
  border: 1px solid var(--q-border);
  border-radius: 6px;
  color: var(--q-text-secondary);
  background: var(--q-bg-surface);
  cursor: pointer;
}
.risk-actions .primary {
  border-color: var(--q-primary);
  color: #fff;
  background: var(--q-primary);
}
</style>
