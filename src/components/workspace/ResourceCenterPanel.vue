<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  SearchOutlined,
  AppstoreOutlined,
  DatabaseOutlined,
  EyeOutlined,
  EyeInvisibleOutlined,
  NodeIndexOutlined,
} from '@ant-design/icons-vue'
import { useLayerStore } from '@/stores/layer'
import { useWorkflowWorkbenchStore } from '@/stores/workflowWorkbench'
import { getWorkflowModels } from '@/services/workflow.service'
import type { Workflow, WorkflowNodeData } from '@/types'

const props = defineProps<{ projectId?: string }>()
const layerStore = useLayerStore()
const workbench = useWorkflowWorkbenchStore()
const search = ref('')
const activeTab = ref<'data' | 'algorithm' | 'model'>('data')
const resourceFilter = ref<'all' | 'visible' | 'hidden'>('all')
const models = ref<Workflow[]>([])
const modelsLoading = ref(false)
const filteredLayers = computed(() =>
  layerStore.layers.filter((item) => {
    const matchesSearch = item.name.toLowerCase().includes(search.value.trim().toLowerCase())
    const matchesFilter = resourceFilter.value === 'all' || (resourceFilter.value === 'visible' ? item.visible : !item.visible)
    return matchesSearch && matchesFilter
  }),
)
const filteredNodes = computed(() =>
  workbench.nodeLibrary.filter((item) =>
    `${item.label} ${item.tool} ${item.category}`.toLowerCase().includes(search.value.trim().toLowerCase()),
  ),
)
const algorithmGroups = computed(() => {
  const domainOrder = [
    '地质信息提取',
    '地球物理数据处理',
    '地球化学数据处理',
    '空间分析',
    '预测区类别划分',
    '定量预测',
    '图件编制',
    '定位预测',
    '遥感数据处理',
  ]
  const domains = new Map<string, Map<string, WorkflowNodeData[]>>()
  for (const node of filteredNodes.value) {
    const domain = node.catalogDomain ?? (node.scenarioTags ?? []).find((tag) => tag !== '通用空间分析') ?? '空间分析'
    const subcategory = node.catalogSubcategory ?? '通用'
    const groups = domains.get(domain) ?? new Map<string, WorkflowNodeData[]>()
    const values = groups.get(subcategory) ?? []
    values.push(node)
    groups.set(subcategory, values)
    domains.set(domain, groups)
  }
  return [...domains.entries()]
    .sort(([left], [right]) => {
      const leftIndex = domainOrder.indexOf(left)
      const rightIndex = domainOrder.indexOf(right)
      return (leftIndex < 0 ? 99 : leftIndex) - (rightIndex < 0 ? 99 : rightIndex) || left.localeCompare(right, 'zh-CN')
    })
    .map(([name, subgroups]) => ({
      name,
      items: [...subgroups.entries()]
        .sort(([left], [right]) => left.localeCompare(right, 'zh-CN'))
        .map(([subcategory, items]) => ({ name: subcategory, items })),
    }))
})
const filteredModels = computed(() =>
  models.value.filter((item) =>
    `${item.name} ${item.category} ${item.description}`.toLowerCase().includes(search.value.trim().toLowerCase()),
  ),
)
const toggleVisibility = (id: string, visible: boolean): void => {
  void layerStore.toggleLayer(id, !visible).catch(() => undefined)
}
const selectAlgorithmTab = (): void => {
  activeTab.value = 'algorithm'
  void workbench.loadLibrary()
}
const loadModels = async (): Promise<void> => {
  modelsLoading.value = true
  try {
    models.value = await getWorkflowModels(props.projectId)
  } catch {
    models.value = []
  } finally {
    modelsLoading.value = false
  }
}
const selectModelTab = (): void => {
  activeTab.value = 'model'
  void loadModels()
}
const drag = (event: DragEvent, value: WorkflowNodeData): void => {
  event.dataTransfer?.setData('application/qcopilot-node', JSON.stringify(value))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copy'
}
const dragModel = (event: DragEvent, workflow: Workflow): void => {
  const node: WorkflowNodeData = {
    nodeType: 'subworkflow',
    tool: `workflow:${workflow.id}`,
    label: workflow.name,
    category: '分析模型',
    description: workflow.description,
    workflowId: workflow.id,
    workflowVersion: workflow.version ?? 1,
    params: {},
    workflowInputPorts: workflow.inputPorts ?? [],
    workflowOutputPortDefinitions: workflow.outputPorts ?? [],
    inputPorts: workflow.inputPorts ?? [],
    outputPorts: workflow.outputPorts ?? [],
  }
  event.dataTransfer?.setData('application/qcopilot-node', JSON.stringify(node))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copy'
}
onMounted(() => void loadModels())
watch(
  () => props.projectId,
  () => void loadModels(),
)
</script>

<template>
  <div class="resource-center">
    <div class="resource-tabs">
      <button type="button" :class="{ active: activeTab === 'data' }" @click="activeTab = 'data'"><DatabaseOutlined /> 数据资源</button>
      <button type="button" :class="{ active: activeTab === 'algorithm' }" @click="selectAlgorithmTab">
        <NodeIndexOutlined /> 算法资源
      </button>
      <button type="button" :class="{ active: activeTab === 'model' }" @click="selectModelTab"><AppstoreOutlined /> 分析模型</button>
    </div>
    <label class="resource-search"
      ><SearchOutlined /><input
        v-model="search"
        type="search"
        :placeholder="activeTab === 'data' ? '搜索数据资源' : activeTab === 'algorithm' ? '搜索算法节点' : '搜索分析模型'"
    /></label>
    <div class="resource-toolbar">
      <span class="resource-count">{{
        activeTab === 'data'
          ? `${filteredLayers.length} 项数据`
          : activeTab === 'algorithm'
            ? `${filteredNodes.length} 个算法`
            : `${filteredModels.length} 个模型`
      }}</span>
      <div v-if="activeTab === 'data'" class="resource-filters" aria-label="数据资源筛选">
        <button type="button" :class="{ active: resourceFilter === 'all' }" @click="resourceFilter = 'all'">全部</button>
        <button type="button" :class="{ active: resourceFilter === 'visible' }" @click="resourceFilter = 'visible'">已显示</button>
        <button type="button" :class="{ active: resourceFilter === 'hidden' }" @click="resourceFilter = 'hidden'">已隐藏</button>
      </div>
    </div>
    <div class="resource-hint">拖动资源到工作流画布即可创建节点</div>
    <div v-if="activeTab === 'data'" class="resource-list">
      <div v-if="!filteredLayers.length" class="resource-empty">当前项目暂无数据资源</div>
      <article
        v-for="layer in filteredLayers"
        :key="layer.id"
        class="resource-item"
        draggable="true"
        @dragstart="
          ($event) => {
            $event.dataTransfer?.setData('application/qcopilot-layer', JSON.stringify(layer))
            if ($event.dataTransfer) $event.dataTransfer.effectAllowed = 'copy'
          }
        "
      >
        <span class="resource-color" :style="{ background: layer.color }" />
        <div>
          <strong :title="layer.name">{{ layer.name }}</strong
          ><small>{{ layer.category }} · {{ layer.type }}</small>
        </div>
        <button
          type="button"
          class="resource-status"
          :class="{ on: layer.visible }"
          :title="layer.visible ? '隐藏图层' : '显示图层'"
          @click="toggleVisibility(layer.id, layer.visible)"
        >
          <EyeOutlined v-if="layer.visible" /><EyeInvisibleOutlined v-else />
          <span>{{ layer.visible ? '已显示' : '隐藏' }}</span>
        </button>
      </article>
    </div>
    <div v-else-if="activeTab === 'algorithm'" class="resource-list">
      <div v-if="!filteredNodes.length" class="resource-empty">正在加载算法资源或暂无匹配节点</div>
      <div v-else class="algorithm-scope-title">
        <span>公共算法</span><em>{{ filteredNodes.length }}</em>
      </div>
      <details v-for="group in algorithmGroups" :key="group.name" class="algorithm-group" open>
        <summary>
          <span>{{ group.name }}</span
          ><em>{{ group.items.length }}</em>
        </summary>
        <details v-for="subcategory in group.items" :key="`${group.name}:${subcategory.name}`" class="algorithm-subgroup" open>
          <summary>
            <span>{{ subcategory.name }}</span
            ><em>{{ subcategory.items.length }}</em>
          </summary>
          <article
            v-for="node in subcategory.items"
            :key="`${node.tool}:${node.toolVersion ?? 'v1'}`"
            class="resource-item algorithm"
            draggable="true"
            @dragstart="drag($event, node)"
          >
            <span class="algorithm-icon"><AppstoreOutlined /></span>
            <div>
              <strong :title="node.label">{{ node.label }}</strong
              ><small>{{ node.category }} · {{ node.toolVersion ?? 'v1' }}</small>
            </div>
            <span class="resource-risk">{{ node.risk ?? 'low' }}</span>
          </article>
        </details>
      </details>
      <div v-if="filteredNodes.length" class="algorithm-scope-empty">我的算法 <em>0</em></div>
    </div>
    <div v-else class="resource-list">
      <div v-if="modelsLoading" class="resource-empty">正在加载分析模型…</div>
      <div v-else-if="!filteredModels.length" class="resource-empty">当前项目暂无已发布模型</div>
      <article
        v-for="workflow in filteredModels"
        :key="workflow.id"
        class="resource-item model"
        draggable="true"
        @dragstart="dragModel($event, workflow)"
      >
        <span class="model-icon"><AppstoreOutlined /></span>
        <div>
          <strong :title="workflow.name">{{ workflow.name }}</strong>
          <small>{{ workflow.category }} · {{ workflow.nodes }} 个节点</small>
        </div>
        <span class="resource-risk">模型</span>
      </article>
    </div>
  </div>
</template>

<style scoped lang="scss">
.resource-center {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  padding: 10px 12px 12px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface);
}
.resource-tabs {
  display: flex;
  min-height: 40px;
  border-bottom: 1px solid var(--q-border);
}
.resource-tabs button {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 1;
  justify-content: center;
  padding: 9px 4px;
  border: 0;
  border-bottom: 2px solid transparent;
  color: var(--q-text-secondary);
  background: transparent;
  cursor: pointer;
  font-size: 12px;
}
.resource-tabs button.active {
  border-bottom-color: var(--q-primary);
  color: var(--q-primary-hover);
}
.resource-search {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 12px 0 8px;
  padding: 8px 9px;
  border: 1px solid var(--q-border);
  border-radius: 7px;
  color: var(--q-text-muted);
  background: var(--q-control-bg);
}
.resource-search:focus-within {
  border-color: var(--q-primary);
}
.resource-search input {
  min-width: 0;
  flex: 1;
  border: 0;
  outline: 0;
  color: var(--q-text-primary);
  background: transparent;
  font: inherit;
  font-size: 11px;
}
.resource-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 25px;
}
.resource-count {
  color: var(--q-text-secondary);
  font-size: 10px;
}
.resource-filters {
  display: flex;
  align-items: center;
  gap: 3px;
}
.resource-filters button {
  padding: 3px 5px;
  border: 1px solid transparent;
  border-radius: 5px;
  color: var(--q-text-muted);
  background: transparent;
  cursor: pointer;
  font-size: 9px;
}
.resource-filters button:hover,
.resource-filters button.active {
  border-color: var(--q-border);
  color: var(--q-primary-hover);
  background: var(--q-control-hover);
}
.resource-hint {
  padding: 3px 3px 9px;
  color: var(--q-text-muted);
  font-size: 10px;
  line-height: 1.4;
}
.resource-list {
  min-height: 0;
  flex: 1;
  overflow: auto;
}
.resource-item {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 9px;
  min-height: 54px;
  padding: 8px 6px;
  border-bottom: 1px solid var(--q-border);
}
.resource-item:hover {
  background: var(--q-control-hover);
}
.resource-item > div {
  min-width: 0;
  flex: 1;
}
.resource-item strong,
.resource-item small {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.resource-item strong {
  color: var(--q-text-primary);
  font-size: 11px;
  font-weight: 600;
}
.resource-item small {
  margin-top: 3px;
  color: var(--q-text-muted);
  font-size: 9px;
}
.resource-color {
  width: 9px;
  height: 9px;
  flex: 0 0 9px;
  border-radius: 50%;
}
.resource-status,
.resource-risk {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  flex: 0 0 auto;
  padding: 3px 5px;
  border: 1px solid transparent;
  border-radius: 5px;
  color: var(--q-text-muted);
  background: transparent;
  cursor: pointer;
  font-size: 9px;
}
.resource-status:hover {
  border-color: var(--q-border);
  background: var(--q-control-hover);
}
.resource-status.on {
  color: var(--q-success);
}
.algorithm {
  cursor: grab;
}

.algorithm-group {
  border-bottom: 1px solid var(--q-border, #edf0f5);
}
.algorithm-scope-title,
.algorithm-scope-empty {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  color: var(--q-text-primary, #334155);
  background: var(--q-info-bg, #f4f8ff);
  font-size: 12px;
  font-weight: 600;
}
.algorithm-scope-title em,
.algorithm-scope-empty em {
  min-width: 20px;
  padding: 1px 6px;
  border-radius: 10px;
  color: var(--q-primary-hover, #2f80ed);
  background: var(--q-info-bg, #eaf3ff);
  font-size: 10px;
  font-style: normal;
  text-align: center;
}
.algorithm-scope-empty {
  margin-top: 4px;
  color: var(--q-text-secondary, #64748b);
  background: transparent;
}

.algorithm-group summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  color: var(--q-text-strong, #334155);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  list-style: none;
}

.algorithm-group summary::-webkit-details-marker {
  display: none;
}

.algorithm-group summary::before {
  content: '›';
  margin-right: 6px;
  color: var(--q-primary, #2f80ed);
  transition: transform 0.16s ease;
}

.algorithm-group[open] summary::before {
  transform: rotate(90deg);
}

.algorithm-group summary span {
  flex: 1;
}

.algorithm-group summary em {
  min-width: 20px;
  padding: 1px 6px;
  border-radius: 10px;
  background: #eaf3ff;
  color: #2f80ed;
  font-size: 11px;
  font-style: normal;
  text-align: center;
}
.algorithm-subgroup {
  margin-left: 10px;
  border-top: 1px solid var(--q-border, #f3f4f6);
}
.algorithm-subgroup summary {
  padding: 6px 10px 6px 14px;
  color: var(--q-text-secondary, #64748b);
  font-size: 11px;
  font-weight: 500;
}
.algorithm-subgroup summary em {
  min-width: 18px;
  padding: 1px 5px;
  border-radius: 9px;
  color: var(--q-primary-hover, #2f80ed);
  background: var(--q-info-bg, #eaf3ff);
  font-size: 10px;
  font-style: normal;
  text-align: center;
}
.algorithm:active {
  cursor: grabbing;
}
.algorithm-icon {
  display: grid;
  width: 27px;
  height: 27px;
  flex: 0 0 27px;
  place-items: center;
  border-radius: 6px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.model {
  cursor: grab;
}
.model:active {
  cursor: grabbing;
}
.model-icon {
  display: grid;
  width: 27px;
  height: 27px;
  flex: 0 0 27px;
  place-items: center;
  border-radius: 6px;
  color: #6f4cc3;
  background: #f0ebff;
}
.resource-risk {
  padding: 2px 5px;
  border-radius: 5px;
  color: var(--q-warning);
  background: var(--q-warning-bg);
}
.resource-empty {
  padding: 32px 10px;
  color: var(--q-text-muted);
  text-align: center;
  font-size: 11px;
}
</style>
