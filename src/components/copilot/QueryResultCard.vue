<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  CheckCircleOutlined,
  CloudDownloadOutlined,
  DatabaseOutlined,
  EditOutlined,
  PlusOutlined,
  ProfileOutlined,
} from '@ant-design/icons-vue'
import type { QueryResultPayload } from '@/types'

const props = withDefaults(defineProps<{ payload: QueryResultPayload; added: boolean; compact?: boolean }>(), { compact: false })
const emit = defineEmits<{ add: []; confirm: []; edit: [payload: QueryResultPayload] }>()
const showRows = ref(false)
const showPlan = ref(false)
const showEditor = ref(false)
const draftPlan = ref<QueryResultPayload['queryPlan'] | null>(null)
const columns = computed(() => props.payload.columns ?? [])
const rows = computed(() => props.payload.rows ?? [])
const hasRows = computed(() => columns.value.length > 0 && rows.value.length > 0)
const queryPlan = computed(() => props.payload.queryPlan)
const filterSummary = computed(() =>
  (queryPlan.value?.filters ?? []).map((filter) =>
    `${filter.column ?? '字段'} ${filter.operator ?? ''} ${String(filter.value ?? '')}`.trim(),
  ),
)
const download = (): void => {
  const blob = new Blob([JSON.stringify({ title: props.payload.title, columns: columns.value, rows: rows.value }, null, 2)], {
    type: 'application/json',
  })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${props.payload.title || 'query-result'}.json`
  anchor.click()
  URL.revokeObjectURL(url)
}
const openEditor = (): void => {
  draftPlan.value = queryPlan.value ? (JSON.parse(JSON.stringify(queryPlan.value)) as QueryResultPayload['queryPlan']) : null
  showEditor.value = Boolean(draftPlan.value)
  showPlan.value = true
}
const closeEditor = (): void => {
  showEditor.value = false
  draftPlan.value = null
}
const updateLimit = (event: Event): void => {
  if (!draftPlan.value) return
  const value = Number((event.target as HTMLInputElement).value)
  draftPlan.value.limit = Number.isFinite(value) ? Math.max(1, Math.min(2000, value)) : 1
}
const updateFilterValue = (index: number, event: Event): void => {
  const filter = draftPlan.value?.filters?.[index]
  if (!filter || filter.column === 'project_id') return
  filter.value = (event.target as HTMLInputElement).value
}
const updateSpatialRelation = (event: Event): void => {
  if (!draftPlan.value?.spatial_plan) return
  draftPlan.value.spatial_plan.relation = (event.target as HTMLSelectElement).value
}
const updateSpatialDistance = (event: Event): void => {
  if (!draftPlan.value?.spatial_plan) return
  const value = Number((event.target as HTMLInputElement).value)
  draftPlan.value.spatial_plan.distance_meters = Number.isFinite(value) ? Math.max(0, value) : undefined
}
const applyEditor = (): void => {
  if (!draftPlan.value) return
  emit('edit', {
    ...props.payload,
    queryPlan: JSON.parse(JSON.stringify(draftPlan.value)) as QueryResultPayload['queryPlan'],
    requiresConfirmation: true,
  })
  showEditor.value = false
}
</script>

<template>
  <div class="query-card" :class="{ compact }">
    <div class="query-card-title">
      <span class="result-icon"><DatabaseOutlined /></span>
      <div>
        <strong>查询结果</strong><small>{{ payload.title }}</small>
      </div>
    </div>
    <p>{{ payload.description }}</p>
    <div v-if="payload.requiresConfirmation" class="query-confirmation">
      <span>执行前请确认查询计划{{ payload.planHash ? `（${payload.planHash.slice(0, 8)}）` : '' }}</span>
      <a-button type="primary" size="small" @click="emit('confirm')">确认执行</a-button>
    </div>
    <div class="metrics">
      <div>
        <span>面要素数</span><strong>{{ payload.count }}</strong>
      </div>
      <div>
        <span>总面积</span><strong>{{ payload.area }}</strong>
      </div>
      <div>
        <span>最小值</span><strong>{{ payload.min }}</strong>
      </div>
      <div>
        <span>最大值</span><strong>{{ payload.max }}</strong>
      </div>
    </div>
    <div v-if="payload.layerId" class="query-layer-name">
      <span>结果图层</span><b>{{ payload.layerName }}</b>
    </div>
    <div v-if="!compact && hasRows" class="attribute-preview">
      <div class="attribute-head">
        <span>属性表预览</span><small>{{ payload.totalReturned ?? rows.length }} 条{{ payload.truncated ? '（已截断）' : '' }}</small>
      </div>
      <button type="button" class="attribute-toggle" @click="showRows = !showRows">{{ showRows ? '收起属性' : '查看属性' }}</button>
      <div v-if="showRows" class="attribute-table-wrap">
        <table class="attribute-table">
          <thead>
            <tr>
              <th v-for="column in columns" :key="column.name">{{ column.displayName ?? column.name }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, index) in rows.slice(0, 8)" :key="index">
              <td v-for="column in columns" :key="column.name">{{ String(row[column.name] ?? '—') }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <div v-if="!compact && queryPlan" class="query-plan-preview">
      <div class="plan-head">
        <span>查询计划</span>
        <div class="plan-actions">
          <button type="button" class="attribute-toggle plan-action" @click="openEditor">
            <EditOutlined />{{ showEditor ? '收起编辑' : '编辑计划' }}
          </button>
          <button type="button" class="attribute-toggle" @click="showPlan = !showPlan">{{ showPlan ? '收起计划' : '查看计划' }}</button>
        </div>
      </div>
      <div v-if="showPlan" class="plan-body">
        <div>
          <span>基表</span><b>{{ queryPlan.base_table ?? '—' }}</b>
        </div>
        <div>
          <span>输出</span><b>{{ queryPlan.output_type ?? queryPlan.query_type ?? '—' }}</b>
        </div>
        <div>
          <span>限制</span><b>{{ queryPlan.limit ?? '—' }} 条</b>
        </div>
        <div v-if="payload.regionHints?.length">
          <span>区域</span><b>{{ payload.regionHints.join('、') }}</b>
        </div>
        <div v-if="queryPlan.spatial_plan">
          <span>空间关系</span
          ><b
            >{{ queryPlan.spatial_plan.relation ?? '—'
            }}{{ queryPlan.spatial_plan.distance_meters ? ` · ${queryPlan.spatial_plan.distance_meters}m` : '' }}</b
          >
        </div>
        <div v-if="filterSummary.length">
          <span>过滤条件</span><b>{{ filterSummary.join('；') }}</b>
        </div>
        <p v-if="queryPlan.explanation">{{ queryPlan.explanation }}</p>
      </div>
      <div v-if="showEditor && draftPlan" class="plan-editor">
        <label>基表<input :value="draftPlan.base_table ?? '—'" disabled /></label>
        <label>返回条数<input type="number" min="1" max="2000" :value="draftPlan.limit ?? 200" @input="updateLimit" /></label>
        <template v-if="draftPlan.spatial_plan">
          <label
            >空间关系
            <select :value="draftPlan.spatial_plan.relation" @change="updateSpatialRelation">
              <option value="within">within</option>
              <option value="intersects">intersects</option>
              <option value="contains">contains</option>
              <option value="dwithin">dwithin</option>
              <option value="nearest">nearest</option>
            </select>
          </label>
          <label v-if="draftPlan.spatial_plan.distance_meters !== undefined"
            >距离（米）<input type="number" min="0" :value="draftPlan.spatial_plan.distance_meters" @input="updateSpatialDistance"
          /></label>
        </template>
        <div v-for="(filter, index) in draftPlan.filters ?? []" :key="`${filter.table}-${filter.column}-${index}`" class="plan-filter">
          <span>{{ filter.column }}</span>
          <select v-model="filter.operator" :disabled="filter.column === 'project_id'">
            <option value="eq">等于</option>
            <option value="ne">不等于</option>
            <option value="gt">大于</option>
            <option value="gte">大于等于</option>
            <option value="lt">小于</option>
            <option value="lte">小于等于</option>
            <option value="like">包含</option>
          </select>
          <input :value="String(filter.value ?? '')" :disabled="filter.column === 'project_id'" @input="updateFilterValue(index, $event)" />
        </div>
        <div class="editor-actions">
          <a-button size="small" @click="closeEditor">取消</a-button
          ><a-button type="primary" size="small" @click="applyEditor">应用并重新校验</a-button>
        </div>
      </div>
    </div>
    <div class="query-actions">
      <a-button v-if="payload.layerId" type="primary" size="small" :disabled="added" @click="emit('add')"
        ><CheckCircleOutlined v-if="added" /><PlusOutlined v-else />{{ added ? '已添加到地图' : '添加到地图' }}</a-button
      >
      <a-button v-if="!compact && hasRows" size="small" @click="showRows = !showRows"
        ><ProfileOutlined />{{ showRows ? '收起属性' : '查看属性' }}</a-button
      >
      <a-button v-if="!compact" size="small" @click="download"><CloudDownloadOutlined />下载 JSON</a-button>
    </div>
  </div>
</template>

<style scoped lang="scss">
.query-card {
  margin: 0 0 14px 32px;
  padding: 12px;
  border: 1px solid var(--q-border-strong);
  border-radius: 8px;
  background: var(--q-bg-surface-soft);
}
.query-card.compact {
  margin: 0;
  padding: 10px;
  border-color: var(--q-border);
  background: var(--q-bg-surface);
}
.query-card.compact .metrics {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.query-card.compact p {
  margin: 8px 0;
  font-size: 11px;
}
.query-card.compact .query-actions {
  margin-top: 7px;
}
.query-card-title {
  display: flex;
  align-items: center;
  gap: 9px;
}
.result-icon {
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border-radius: 7px;
  color: #8d5bd8;
  background: rgba(141, 91, 216, 0.14);
  font-size: 16px;
}
.query-card-title div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.query-card-title strong {
  color: var(--q-text-primary);
  font-size: 13px;
}
.query-card-title small {
  color: var(--q-text-secondary);
}
p {
  margin: 12px 0;
  color: var(--q-text-secondary);
  font-size: 12px;
  line-height: 1.6;
}
.metrics {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
  padding: 9px 0;
  border-top: 1px solid var(--q-border);
  border-bottom: 1px solid var(--q-border);
}
.metrics div {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 4px;
}
.metrics span {
  color: var(--q-text-muted);
  font-size: 10px;
}
.metrics strong {
  overflow: hidden;
  color: var(--q-text-primary);
  font-size: 13px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.query-layer-name {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  padding: 9px 0;
  color: var(--q-text-muted);
  font-size: 11px;
}
.query-layer-name b {
  overflow: hidden;
  color: #8d5bd8;
  font-weight: 500;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.query-confirmation {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin: 8px 0;
  padding: 8px;
  border: 1px solid rgba(245, 181, 66, 0.5);
  border-radius: 6px;
  color: var(--q-warning);
  background: var(--q-warning-bg);
  font-size: 11px;
}
.query-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.query-actions :deep(.ant-btn) {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
}
.attribute-preview {
  position: relative;
  margin: 8px 0;
  padding-top: 8px;
  border-top: 1px solid var(--q-border);
}
.attribute-head {
  display: flex;
  justify-content: space-between;
  color: var(--q-text-secondary);
  font-size: 11px;
}
.attribute-head small {
  color: var(--q-text-muted);
}
.attribute-toggle {
  position: absolute;
  top: 4px;
  right: 0;
  border: 0;
  color: var(--q-primary-hover);
  background: none;
  font-size: 10px;
  cursor: pointer;
}
.attribute-table-wrap {
  max-width: 100%;
  margin-top: 8px;
  overflow-x: auto;
}
.attribute-table {
  width: 100%;
  border-collapse: collapse;
  color: var(--q-text-secondary);
  font-size: 10px;
  white-space: nowrap;
}
.attribute-table th,
.attribute-table td {
  padding: 4px 6px;
  border: 1px solid var(--q-border);
  text-align: left;
}
.attribute-table th {
  color: var(--q-text-primary);
  background: var(--q-bg-surface-raised);
}
.query-plan-preview {
  margin: 8px 0;
  padding-top: 8px;
  border-top: 1px solid var(--q-border);
}
.plan-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--q-text-secondary);
  font-size: 11px;
}
.plan-actions {
  display: flex;
  gap: 10px;
}
.plan-action {
  position: static;
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.plan-body {
  display: grid;
  gap: 6px;
  margin-top: 8px;
  padding: 8px;
  border-radius: 6px;
  background: var(--q-bg-surface-raised);
  color: var(--q-text-secondary);
  font-size: 10px;
}
.plan-body div {
  display: flex;
  justify-content: space-between;
  gap: 10px;
}
.plan-body span {
  color: var(--q-text-muted);
}
.plan-body b {
  color: var(--q-text-primary);
  font-weight: 500;
  text-align: right;
  word-break: break-word;
}
.plan-body p {
  margin: 2px 0 0;
  padding-top: 6px;
  border-top: 1px solid var(--q-border);
  font-size: 10px;
}
.plan-editor {
  display: grid;
  gap: 7px;
  margin-top: 8px;
  padding: 9px;
  border: 1px solid var(--q-primary);
  border-radius: 6px;
  background: var(--q-bg-surface);
  color: var(--q-text-secondary);
  font-size: 10px;
}
.plan-editor label {
  display: grid;
  grid-template-columns: 72px 1fr;
  align-items: center;
  gap: 8px;
}
.plan-editor input,
.plan-editor select {
  min-width: 0;
  padding: 4px 6px;
  border: 1px solid var(--q-border);
  border-radius: 4px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface-raised);
  font-size: 10px;
}
.plan-filter {
  display: grid;
  grid-template-columns: 1fr 82px 1fr;
  gap: 5px;
  align-items: center;
}
.plan-filter span {
  overflow: hidden;
  color: var(--q-text-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.editor-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
  padding-top: 3px;
}
</style>
