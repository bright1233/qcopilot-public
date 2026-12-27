<script setup lang="ts">
import { computed, ref } from 'vue'
import type { LayerItem, WorkflowNodeData } from '@/types'

const props = defineProps<{ nodes: WorkflowNodeData[]; layers?: LayerItem[] }>()
const emit = defineEmits<{ add: [node: WorkflowNodeData]; 'add-layer': [layer: LayerItem] }>()
const search = ref('')
const filteredNodes = computed(() => {
  const needle = search.value.trim().toLowerCase()
  if (!needle) return props.nodes
  return props.nodes.filter((node) =>
    `${node.tool} ${node.label} ${node.description ?? ''} ${(node.scenarioTags ?? []).join(' ')}`.toLowerCase().includes(needle),
  )
})
const grouped = computed((): Array<[string, WorkflowNodeData[]]> =>
  Array.from(
    filteredNodes.value.reduce((groups, node) => {
      const current = groups.get(node.catalogSubcategory || node.category) ?? []
      current.push(node)
      groups.set(node.catalogSubcategory || node.category, current)
      return groups
    }, new Map<string, WorkflowNodeData[]>()),
  ),
)
const startDrag = (event: DragEvent, node: WorkflowNodeData): void => {
  event.dataTransfer?.setData('application/qcopilot-node', JSON.stringify(node))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copy'
}
const startLayerDrag = (event: DragEvent, layer: LayerItem): void => {
  event.dataTransfer?.setData('application/qcopilot-layer', JSON.stringify(layer))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copy'
}
</script>

<template>
  <aside class="node-palette">
    <div class="palette-search"><span>⌕</span><input v-model="search" aria-label="搜索节点名称" placeholder="搜索算法、来源或场景" /></div>
    <div v-if="!grouped.length" class="palette-empty">暂无匹配算法</div>
    <section v-for="[category, nodes] in grouped" :key="category">
      <h3>{{ category }} <span>⌃</span></h3>
      <div class="node-list">
        <button
          v-for="node in nodes"
          :key="node.tool + node.label"
          type="button"
          draggable="true"
          @dragstart="startDrag($event, node)"
          @click="emit('add', node)"
        >
          <i
            :class="
              node.category === '空间分析'
                ? 'purple'
                : node.category === '数据输入'
                  ? 'blue'
                  : node.category === '输出'
                    ? 'orange'
                    : 'green'
            "
          />
          <span>{{ node.label }}</span
          ><small v-if="node.tool">{{ node.tool }}</small>
        </button>
      </div>
    </section>
    <section v-if="props.layers?.length" class="layer-palette-section">
      <h3>项目数据 <span>⌃</span></h3>
      <div class="node-list">
        <button
          v-for="layer in props.layers"
          :key="`layer-${layer.id}`"
          type="button"
          draggable="true"
          @dragstart="startLayerDrag($event, layer)"
          @click="emit('add-layer', layer)"
        >
          <i class="blue" />
          <span>{{ layer.name }}</span
          ><small>{{ layer.type }}</small>
        </button>
      </div>
    </section>
  </aside>
</template>

<style scoped lang="scss">
.node-palette {
  width: 100%;
  min-height: 0;
  padding: 12px;
  overflow: auto;
  border-right: 1px solid var(--q-border);
  color: var(--q-text-body);
  background: var(--q-workflow-panel-bg);
}
.palette-search {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 14px;
  padding: 9px;
  border: 1px solid var(--q-border);
  border-radius: 6px;
  background: var(--q-control-bg);
  font-size: var(--q-meta-size);
}
.palette-search span {
  color: var(--q-text-secondary);
}
.palette-search input {
  width: 100%;
  border: 0;
  outline: 0;
  color: var(--q-text-primary);
  background: transparent;
  font-size: var(--q-meta-size);
}
.palette-empty {
  padding: 18px 8px;
  color: var(--q-text-tertiary);
  text-align: center;
}
.node-palette section {
  margin-bottom: 17px;
}
.node-palette h3 {
  display: flex;
  justify-content: space-between;
  margin: 0 0 8px;
  color: var(--q-text-primary);
  font-size: var(--q-body-size);
  font-weight: 500;
}
.node-palette h3 span {
  color: var(--q-text-muted);
}
.node-list {
  display: grid;
  gap: 5px;
}
.node-list button {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 8px;
  border: 1px solid var(--q-border);
  border-radius: 5px;
  color: var(--q-text-secondary);
  background: var(--q-bg-surface-raised);
  font-size: var(--q-meta-size);
  text-align: left;
  cursor: grab;
}
.node-list button span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.node-list button small {
  margin-left: auto;
  color: var(--q-text-tertiary);
  font-size: 10px;
}
.node-list button:hover {
  border-color: var(--q-card-selected-border);
  color: var(--q-text-primary);
  background: var(--q-card-selected-bg);
}
.node-list i {
  width: 6px;
  height: 6px;
  flex: 0 0 6px;
  border-radius: 50%;
}
.blue {
  background: var(--q-node-input);
}
.purple {
  background: var(--q-node-spatial);
}
.green {
  background: var(--q-node-processing);
}
.orange {
  background: var(--q-node-output);
}
.layer-palette-section {
  padding-top: 8px;
  border-top: 1px solid var(--q-border);
}
</style>
