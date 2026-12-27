<script setup lang="ts">
import { computed, ref } from 'vue'
import { FilterOutlined, SearchOutlined, DownOutlined, RightOutlined, AppstoreOutlined, SettingOutlined } from '@ant-design/icons-vue'
import { useLayerStore } from '@/stores/layer'
import { layerStyleLabel, rasterStyleLabel } from '@/utils/layerStyle'

const layerStore = useLayerStore()
const search = ref('')
const filterType = ref('全部类型')
const layerError = ref('')
const collapsed = ref<Record<string, boolean>>({})

const groups = computed(() => {
  const groupMap = new Map<string, typeof layerStore.layers>()
  layerStore.layers.forEach((layer) => {
    if (!groupMap.has(layer.category)) groupMap.set(layer.category, [])
    groupMap.get(layer.category)?.push(layer)
  })
  return Array.from(groupMap.entries()).map(([name, layers]) => ({ name, layers }))
})

const filteredGroups = computed(() =>
  groups.value
    .map((group) => ({
      ...group,
      layers: group.layers.filter(
        (layer) =>
          layer.name.toLowerCase().includes(search.value.toLowerCase()) &&
          (filterType.value === '全部类型' || layer.type === filterType.value),
      ),
    }))
    .filter((group) => group.layers.length > 0),
)

const isCollapsed = (name: string): boolean => Boolean(collapsed.value[name])
const toggleGroup = (name: string): void => {
  collapsed.value[name] = !collapsed.value[name]
}
const handleLayerMutation = (mutation: Promise<void>): void => {
  void mutation.catch((error: unknown) => {
    layerError.value = error instanceof Error ? error.message : '图层状态保存失败'
  })
}
const handleCheckboxChange = (id: string, event: { target: { checked: boolean } }): void =>
  handleLayerMutation(layerStore.toggleLayer(id, event.target.checked))
const handleOpacityChange = (id: string, value: number): void =>
  handleLayerMutation(layerStore.setOpacity(id, Math.max(0, Math.min(100, Number(value))) / 100))
const rasterSummary = (layer: (typeof layerStore.layers)[number]): string => {
  const statistics = layer.rasterStatistics ?? layer.legendConfig ?? {}
  const min = typeof statistics.min === 'number' ? statistics.min.toFixed(1) : '—'
  const max = typeof statistics.max === 'number' ? statistics.max.toFixed(1) : '—'
  const unit =
    typeof statistics.unit === 'string' ? statistics.unit : layer.colorRamp === 'aspect' || layer.colorRamp === 'slope' ? '°' : 'm'
  return `${rasterStyleLabel(layer)} · ${min}–${max} ${unit}`
}
const retryLoad = (): void => {
  void layerStore.load(layerStore.projectId ?? undefined)
}
</script>

<template>
  <aside class="layer-panel panel">
    <div class="layer-heading">
      <strong>图层管理</strong>
      <div class="layer-filters">
        <FilterOutlined /><a-select
          v-model:value="filterType"
          size="small"
          :options="
            ['全部类型', 'vector', 'point', 'raster', 'result'].map((value) => ({
              label: value === '全部类型' ? value : `类型：${value}`,
              value,
            }))
          "
        />
      </div>
    </div>
    <a-input v-model:value="search" size="small" placeholder="搜索图层名称" class="layer-search">
      <template #prefix><SearchOutlined /></template>
    </a-input>
    <div class="layer-hint">栅格图层支持多选叠加，可通过透明度滑块调整</div>
    <a-alert v-if="layerError" type="error" :message="layerError" show-icon closable @close="layerError = ''" />
    <div v-if="layerStore.loading" class="layer-state">正在加载服务端图层…</div>
    <div v-else-if="layerStore.error" class="layer-state layer-state-error">
      <span>{{ layerStore.error }}</span>
      <button type="button" @click="retryLoad">重试</button>
    </div>
    <div v-else-if="layerStore.loaded && !layerStore.layers.length" class="layer-state">
      {{ layerStore.projectId ? '当前项目暂无图层。' : '请先选择项目。' }}
    </div>

    <div class="layer-groups">
      <section v-for="group in filteredGroups" :key="group.name" class="layer-group">
        <button class="group-heading" type="button" @click="toggleGroup(group.name)">
          <component :is="isCollapsed(group.name) ? RightOutlined : DownOutlined" />
          <AppstoreOutlined />
          <span>{{ group.name }}</span>
          <em v-if="group.name === 'AI生成结果'">{{ group.layers.length }}</em>
        </button>
        <div v-show="!isCollapsed(group.name)" class="group-items">
          <div v-for="layer in group.layers" :key="layer.id" class="layer-row" :class="{ ai: layer.isAi }">
            <a-checkbox :checked="layer.visible" @change="handleCheckboxChange(layer.id, $event)" />
            <span class="layer-color" :style="{ background: layer.color }" />
            <span class="layer-name" :title="layer.name">{{ layer.name }}</span>
            <span v-if="layer.type === 'raster' && layerStore.rasterStatus[layer.id] === 'loading'" class="layer-count">加载中</span>
            <span v-else-if="layer.type === 'raster' && layerStore.rasterStatus[layer.id] === 'error'" class="layer-count layer-count-error"
              >栅格失败</span
            >
            <span v-else-if="layer.type === 'raster'" class="layer-count" :title="rasterSummary(layer)">栅格</span>
            <span v-else-if="layerStore.featureStats[layer.id]?.status === 'loading'" class="layer-count">加载中</span>
            <span v-else-if="layerStore.featureStats[layer.id]?.status === 'error'" class="layer-count layer-count-error">失败</span>
            <span v-else-if="layerStore.featureStats[layer.id]" class="layer-count" :title="`${layerStyleLabel(layer)}：已加载 / 总数`">
              {{ layerStore.featureStats[layer.id].loaded.toLocaleString() }}/{{ layerStore.featureStats[layer.id].total.toLocaleString() }}
            </span>
            <span v-else class="layer-count" :title="layerStyleLabel(layer)">
              {{ layerStyleLabel(layer) }}
            </span>
            <a-popover trigger="click" placement="rightTop">
              <template #content>
                <div class="opacity-popover">
                  <div class="opacity-popover-heading">
                    <span>透明度</span><strong>{{ Math.round((layer.opacity ?? 1) * 100) }}%</strong>
                  </div>
                  <a-slider
                    :value="Math.round((layer.opacity ?? 1) * 100)"
                    :min="0"
                    :max="100"
                    :step="5"
                    :tooltip-open="false"
                    @change="handleOpacityChange(layer.id, $event as number)"
                  />
                </div>
              </template>
              <button class="layer-settings" type="button" :aria-label="`设置图层 ${layer.name}`" title="图层设置">
                <SettingOutlined />
              </button>
            </a-popover>
          </div>
        </div>
      </section>
    </div>

    <div class="layer-summary">
      <div>
        <span>项目图层</span><em>{{ layerStore.layers.length }}</em
        ><DownOutlined />
      </div>
      <div>
        <span>AI生成结果</span><em class="ai-count">{{ layerStore.aiLayers.length }}</em
        ><DownOutlined />
      </div>
    </div>
  </aside>
</template>

<style scoped lang="scss">
.layer-panel {
  display: flex;
  min-height: 0;
  flex-direction: column;
  padding: 14px 10px 10px;
  overflow: hidden;
  border-radius: 9px;
  background: var(--q-bg-surface);
  box-shadow: none;
}
.layer-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 5px 12px;
  color: var(--q-text-primary);
}
.layer-filters {
  min-width: 0;
}
.layer-filters :deep(.ant-select) {
  width: 92px;
}
.layer-heading strong {
  font-size: 15px;
}
.layer-heading div {
  display: flex;
  gap: 15px;
  color: var(--q-text-secondary);
  font-size: 13px;
}
.collapse-icon {
  font-size: 11px;
}
.layer-search {
  margin-bottom: 9px;
}
.layer-hint {
  margin: -2px 4px 8px;
  color: var(--q-primary-hover);
  font-size: 10px;
  line-height: 1.4;
}
.layer-state {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin: 2px 0 8px;
  padding: 8px 9px;
  border: 1px solid var(--q-border);
  border-radius: 5px;
  color: var(--q-text-secondary);
  background: var(--q-bg-surface-soft);
  font-size: 11px;
  line-height: 1.45;
}
.layer-state-error {
  border-color: rgba(246, 118, 126, 0.42);
  color: var(--q-error);
}
.layer-state button {
  flex: 0 0 auto;
  padding: 2px 7px;
  border: 1px solid var(--q-border-strong);
  border-radius: 4px;
  color: var(--q-text-primary);
  background: var(--q-info-bg);
  cursor: pointer;
}
.layer-groups {
  flex: 1;
  min-width: 0;
  overflow: auto;
  overflow-x: hidden;
}
.layer-groups::-webkit-scrollbar {
  width: 4px;
}
.layer-groups::-webkit-scrollbar-thumb {
  border-radius: 3px;
  background: var(--q-border-strong);
}
.layer-group {
  border-bottom: 1px solid var(--q-border);
}
.group-heading {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 6px;
  padding: 8px 4px 6px;
  border: 0;
  color: var(--q-text-secondary);
  background: transparent;
  font-size: 12px;
  text-align: left;
  cursor: pointer;
}
.group-heading :deep(.anticon:first-child) {
  color: var(--q-text-muted);
  font-size: 10px;
}
.group-heading :deep(.anticon:nth-child(2)) {
  color: var(--q-header-icon);
}
.group-heading span {
  flex: 1;
}
.group-heading em {
  padding: 1px 5px;
  border-radius: 8px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: 10px;
  font-style: normal;
}
.group-items {
  padding: 0 0 5px 3px;
}
.layer-row {
  display: flex;
  min-width: 0;
  min-height: 30px;
  align-items: center;
  gap: 6px;
  padding: 4px 3px;
  border-radius: 5px;
  color: var(--q-text-secondary);
  font-size: 12px;
}
.layer-row:hover {
  background: var(--q-control-hover);
}
.layer-row.ai {
  color: #7a52b8;
  background: rgba(124, 74, 184, 0.12);
}
.layer-row :deep(.ant-checkbox-inner) {
  width: 14px;
  height: 14px;
  border-color: var(--q-border-strong);
  background: var(--q-control-bg);
}
.layer-row :deep(.ant-checkbox) {
  flex: 0 0 auto;
}
.layer-row :deep(.ant-checkbox-checked .ant-checkbox-inner) {
  border-color: var(--q-primary);
  background: var(--q-primary);
}
.layer-color {
  flex: 0 0 13px;
  width: 13px;
  height: 3px;
  border-radius: 2px;
  box-shadow: 0 0 7px currentColor;
}
.layer-name {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.layer-count {
  flex: 0 0 auto;
  width: 42px;
  max-width: 42px;
  overflow: hidden;
  color: var(--q-text-secondary);
  font-size: 9px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.layer-count-error {
  color: var(--q-error);
}
.layer-settings {
  display: grid;
  flex: 0 0 24px;
  width: 24px;
  height: 24px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 5px;
  color: var(--q-text-muted);
  background: transparent;
  cursor: pointer;
}
.layer-settings:hover,
.layer-settings:focus-visible {
  color: var(--q-primary-hover);
  background: var(--q-control-hover);
  outline: none;
}
.opacity-popover {
  width: 180px;
}
.opacity-popover-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 4px;
  color: var(--q-text-secondary);
  font-size: 12px;
}
.opacity-popover-heading strong {
  color: var(--q-primary-hover);
  font-size: 12px;
}
.layer-summary {
  padding: 8px 4px 0;
  color: var(--q-text-secondary);
  font-size: 12px;
}
.layer-summary div {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 6px 0;
}
.layer-summary span {
  flex: 1;
}
.layer-summary em {
  color: var(--q-primary-hover);
  font-style: normal;
}
.layer-summary .ai-count {
  color: #7a52b8;
}
.layer-summary :deep(.anticon) {
  color: var(--q-text-muted);
  font-size: 10px;
}
</style>
