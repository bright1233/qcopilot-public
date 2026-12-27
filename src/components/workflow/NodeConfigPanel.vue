<script setup lang="ts">
import { computed, ref, toRaw, watch } from 'vue'
import type { Node } from '@vue-flow/core'
import type { WorkflowNodeData, WorkflowParameterDefinition, WorkflowPortData } from '@/types'

const props = defineProps<{ node: Node<WorkflowNodeData> | null; defaultOutput?: boolean }>()
const emit = defineEmits<{
  update: [node: Node<WorkflowNodeData>]
  'dirty-change': [dirty: boolean]
}>()
const activeTab = ref('params')
const draft = ref<WorkflowNodeData | null>(null)
const baseline = ref('')
const validationErrors = ref<string[]>([])

const cloneData = (data: WorkflowNodeData): WorkflowNodeData => JSON.parse(JSON.stringify(toRaw(data))) as WorkflowNodeData
const serialize = (data: WorkflowNodeData | null): string => JSON.stringify(data)
const resetDraft = (): void => {
  draft.value = props.node?.data ? cloneData(props.node.data) : null
  baseline.value = serialize(draft.value)
  validationErrors.value = []
}
watch(() => props.node?.id, resetDraft, { immediate: true })
watch(
  () => props.node?.data,
  () => {
    if (!configDirty.value) resetDraft()
  },
  { deep: true },
)

const hasNode = computed(() => Boolean(props.node && draft.value))
const dataRefLabel = computed(
  () =>
    draft.value?.dataRef?.layerId || String((draft.value?.metadata?.data_ref as { layer_id?: unknown } | undefined)?.layer_id || '未绑定'),
)
const configDirty = computed(() => serialize(draft.value) !== baseline.value)
watch(configDirty, (value) => emit('dirty-change', value), { immediate: true })
const outputPorts = computed<WorkflowPortData[]>(() =>
  draft.value?.outputPorts?.length
    ? draft.value.outputPorts
    : [
        {
          name: 'output',
          dataType: 'Artifact',
          required: true,
          description: '节点执行产生的标准结果',
        },
      ],
)
const exposedCount = computed(() => outputPorts.value.filter((port) => isOutputExposed(port.name)).length)
const layerOutputConfig = (portName: string): { enabled?: boolean; name?: string; level?: 'intermediate' | 'final'; visible?: boolean } =>
  draft.value?.outputLayers?.[portName] ?? {}
const isLayerPublished = (portName: string): boolean => layerOutputConfig(portName).enabled !== false
const setLayerOutput = (portName: string, patch: Record<string, unknown>): void => {
  if (!draft.value) return
  const current = layerOutputConfig(portName)
  draft.value = {
    ...draft.value,
    outputLayers: { ...(draft.value.outputLayers ?? {}), [portName]: { ...current, ...patch } },
  }
}

const updateData = (patch: Partial<WorkflowNodeData>): void => {
  if (!draft.value) return
  draft.value = { ...draft.value, ...patch }
}
const parameterDefinition = (key: string): WorkflowParameterDefinition => draft.value?.parameterDefinitions?.[key] ?? {}
const updateParam = (key: string, value: unknown): void => {
  if (!draft.value) return
  const current = draft.value.params[key]
  let normalized: unknown
  if (Array.isArray(current)) {
    try {
      normalized = typeof value === 'string' ? JSON.parse(value) : value
    } catch {
      normalized = value
    }
  } else if (typeof current === 'number') {
    normalized = Number(value ?? 0)
  } else if (typeof current === 'boolean') {
    normalized = Boolean(value)
  } else {
    normalized = String(value ?? '')
  }
  draft.value = { ...draft.value, params: { ...draft.value.params, [key]: normalized } }
}
const updateAlias = (portName: string, value: string): void => {
  if (!draft.value) return
  draft.value = {
    ...draft.value,
    outputAliases: { ...draft.value.outputAliases, [portName]: value },
  }
}
const defaultExposedPorts = (): string[] => (props.defaultOutput && outputPorts.value[0] ? [outputPorts.value[0].name] : [])
const isOutputExposed = (portName: string): boolean => (draft.value?.workflowOutputPorts ?? defaultExposedPorts()).includes(portName)
const setOutputExposed = (portName: string, checked: boolean): void => {
  if (!draft.value) return
  if (checked && draft.value.disabled) {
    validationErrors.value = ['停用节点不能作为工作流最终结果，请先启用节点。']
    return
  }
  const current = new Set(draft.value.workflowOutputPorts ?? defaultExposedPorts())
  if (checked) current.add(portName)
  else current.delete(portName)
  draft.value = { ...draft.value, workflowOutputPorts: [...current] }
}
const outputAliasError = (portName: string): string =>
  validationErrors.value.find((item) => item.startsWith(`${portName}：`))?.replace(`${portName}：`, '') ?? ''
const validateDraft = (): boolean => {
  if (!draft.value) return false
  const errors: string[] = []
  const aliasNames = new Map<string, string>()
  const exposedNames = new Map<string, string>()
  for (const port of outputPorts.value) {
    const alias = draft.value.outputAliases?.[port.name]?.trim() ?? ''
    if (alias) {
      if (!/^[-\w\p{L}]{1,64}$/u.test(alias)) {
        errors.push(`${port.name}：结果名称只能包含中文、字母、数字、下划线或短横线，长度不超过 64。`)
      }
      const previous = aliasNames.get(alias)
      if (previous) errors.push(`${port.name}：结果名称与输出端口“${previous}”重复。`)
      else aliasNames.set(alias, port.name)
    }
    if (!isOutputExposed(port.name)) continue
    const effectiveName = alias || `${props.node?.id ?? 'node'}_${port.name}`
    const previousExposed = exposedNames.get(effectiveName)
    if (previousExposed && previousExposed !== port.name) {
      errors.push(`${port.name}：工作流结果名称与输出端口“${previousExposed}”重复。`)
    } else exposedNames.set(effectiveName, port.name)
  }
  validationErrors.value = errors
  if (errors.length) activeTab.value = 'output'
  return errors.length === 0
}
const saveDraft = (): boolean => {
  if (!props.node || !draft.value) return false
  if (!validateDraft()) return false
  if (!configDirty.value) return true
  const data = cloneData(draft.value)
  baseline.value = serialize(data)
  emit('update', { ...props.node, data })
  return true
}
const cancelDraft = (): void => resetDraft()
defineExpose({ saveDraft, cancelDraft })
const displayParameterName = (key: string): string => parameterDefinition(key).title || key
const riskLabel = computed(
  () => ({ low: '低风险', medium: '中风险', high: '高风险', critical: '严重风险' })[draft.value?.risk ?? 'low'] ?? draft.value?.risk,
)
</script>

<template>
  <aside class="node-config">
    <template v-if="hasNode && node && draft">
      <div class="config-scroll">
        <div class="config-title">
          <span class="config-icon">✦</span>
          <div class="config-heading">
            <strong>{{ draft.label }}</strong>
            <small>{{ draft.tool }} · {{ draft.toolVersion ?? 'v1' }}</small>
          </div>
          <span v-if="configDirty" class="draft-badge">未保存</span>
        </div>
        <p v-if="draft.description" class="config-description">{{ draft.description }}</p>
        <div class="config-risk">{{ riskLabel }}</div>

        <a-tabs v-model:active-key="activeTab" size="small">
          <a-tab-pane key="params" tab="参数配置">
            <div class="section-intro"><strong>基础设置</strong><span>修改内容仅在保存配置后写入工作流。</span></div>
            <div class="param-field">
              <label>节点名称</label>
              <a-input :value="draft.label" size="small" @update:value="updateData({ label: $event })" />
            </div>
            <div class="node-state-row">
              <span><strong>启用节点</strong><small>停用后执行时自动跳过</small></span>
              <a-switch :checked="!draft.disabled" size="small" @change="updateData({ disabled: !$event })" />
            </div>
            <div v-if="draft.nodeType === 'data'" class="data-ref-card">
              <strong>数据来源</strong>
              <span>{{ dataRefLabel }}</span>
              <small>数据节点通过项目图层权限读取，不能填写本地文件路径。</small>
            </div>
            <div v-if="Object.keys(draft.params).length" class="parameter-section-title">工具参数</div>
            <div v-for="(value, key) in draft.params" :key="key" class="param-field">
              <label>{{ displayParameterName(String(key)) }}</label>
              <a-select
                v-if="parameterDefinition(String(key)).enum?.length"
                :value="value"
                size="small"
                :options="parameterDefinition(String(key)).enum?.map((item) => ({ label: String(item), value: item }))"
                @update:value="updateParam(String(key), $event)"
              />
              <a-switch v-else-if="typeof value === 'boolean'" :checked="value" size="small" @change="updateParam(String(key), $event)" />
              <a-input-number
                v-else-if="typeof value === 'number'"
                :value="value"
                size="small"
                @update:value="updateParam(String(key), $event)"
              />
              <a-textarea
                v-else-if="Array.isArray(value)"
                :value="JSON.stringify(value)"
                :auto-size="{ minRows: 2, maxRows: 4 }"
                size="small"
                @update:value="updateParam(String(key), $event)"
              />
              <a-input v-else :value="String(value)" size="small" @update:value="updateParam(String(key), $event)" />
              <small v-if="parameterDefinition(String(key)).description" class="field-help">
                {{ parameterDefinition(String(key)).description }}
              </small>
            </div>
            <div v-if="!Object.keys(draft.params).length" class="config-empty">当前节点没有需要填写的工具参数。</div>
          </a-tab-pane>

          <a-tab-pane key="output" tab="输出配置">
            <div class="section-intro output-intro">
              <strong>输出端口</strong>
              <span>已暴露 {{ exposedCount }}/{{ outputPorts.length }} 个端口，可供工作流结果和后续节点使用。</span>
            </div>
            <div class="output-list">
              <article v-for="port in outputPorts" :key="port.name" class="output-card">
                <div class="output-card-title">
                  <span class="port-dot" />
                  <div>
                    <strong>{{ port.name }}</strong
                    ><small>{{ port.description || '工具契约定义的输出端口' }}</small>
                  </div>
                </div>
                <div class="port-tags">
                  <span>{{ port.dataType }}</span
                  ><span>{{ port.multiple ? '多结果' : '单结果' }}</span>
                </div>
                <label class="output-label">结果名称</label>
                <a-input
                  :value="draft.outputAliases?.[port.name] ?? ''"
                  :placeholder="`${node.id}_${port.name}`"
                  size="small"
                  @update:value="updateAlias(port.name, $event)"
                />
                <label class="output-label">输出图层名称</label>
                <a-input
                  :value="layerOutputConfig(port.name).name ?? ''"
                  :placeholder="`${draft.label}-${port.name}`"
                  size="small"
                  @update:value="setLayerOutput(port.name, { name: $event })"
                />
                <div class="expose-row">
                  <span><strong>发布为空间图层</strong><small>中间结果和最终结果均可在项目图层树中查看</small></span>
                  <a-switch
                    :checked="isLayerPublished(port.name)"
                    size="small"
                    @change="setLayerOutput(port.name, { enabled: Boolean($event) })"
                  />
                </div>
                <div v-if="isLayerPublished(port.name)" class="layer-output-options">
                  <label>结果级别</label>
                  <a-select
                    :value="layerOutputConfig(port.name).level ?? (isOutputExposed(port.name) ? 'final' : 'intermediate')"
                    size="small"
                    :options="[
                      { label: '中间结果', value: 'intermediate' },
                      { label: '最终结果', value: 'final' },
                    ]"
                    @update:value="setLayerOutput(port.name, { level: $event })"
                  />
                  <label>重新进入项目后默认显示</label>
                  <a-switch
                    :checked="layerOutputConfig(port.name).visible ?? isOutputExposed(port.name)"
                    size="small"
                    @change="setLayerOutput(port.name, { visible: Boolean($event) })"
                  />
                </div>
                <small v-if="outputAliasError(port.name)" class="field-error">{{ outputAliasError(port.name) }}</small>
                <div class="expose-row">
                  <span><strong>作为工作流结果</strong><small>运行完成后可在成果和报告中引用</small></span>
                  <a-switch :checked="isOutputExposed(port.name)" size="small" @change="setOutputExposed(port.name, Boolean($event))" />
                </div>
              </article>
            </div>
            <div v-if="validationErrors.length && activeTab === 'output'" class="output-errors">
              <div v-for="error in validationErrors" :key="error">{{ error }}</div>
            </div>
            <div class="output-tip">节点间连线始终可以消费端口；此开关只控制是否发布为整个工作流的最终结果。</div>
          </a-tab-pane>
        </a-tabs>
      </div>

      <footer class="config-actions">
        <span>{{ configDirty ? '存在未保存的节点配置' : '节点配置已同步' }}</span>
        <div>
          <a-button size="small" :disabled="!configDirty" @click="cancelDraft">取消</a-button
          ><a-button size="small" type="primary" :disabled="!configDirty" @click="saveDraft">保存配置</a-button>
        </div>
      </footer>
    </template>
    <div v-else class="empty-config">
      <span>⌁</span>
      <p>选择一个节点<br />在这里编辑参数</p>
    </div>
  </aside>
</template>

<style scoped lang="scss">
.node-config {
  display: flex;
  width: 100%;
  min-height: 0;
  flex-direction: column;
  overflow: hidden;
  border-left: 1px solid var(--q-border);
  color: var(--q-text-body);
  background: var(--q-workflow-panel-bg);
}
.config-scroll {
  min-height: 0;
  flex: 1;
  padding: 14px;
  overflow: auto;
}
.config-title {
  display: flex;
  align-items: center;
  gap: 9px;
  padding-bottom: 13px;
  border-bottom: 1px solid var(--q-border);
}
.config-icon {
  display: grid;
  width: 31px;
  height: 31px;
  flex: 0 0 31px;
  place-items: center;
  border-radius: 8px;
  color: var(--q-node-output);
  background: var(--q-warning-bg);
}
.config-heading {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 4px;
}
.config-heading strong {
  overflow: hidden;
  color: var(--q-text-primary);
  font-size: 13px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.config-heading small {
  color: var(--q-text-muted);
  font-size: var(--q-meta-size);
}
.draft-badge {
  padding: 2px 6px;
  border-radius: 10px;
  color: var(--q-warning);
  background: var(--q-warning-bg);
  font-size: 9px;
}
.config-risk {
  display: inline-flex;
  margin-bottom: 3px;
  padding: 2px 7px;
  border-radius: 10px;
  color: var(--q-warning);
  background: var(--q-warning-bg);
  font-size: 9px;
}
.config-description {
  margin: 13px 0 8px;
  color: var(--q-text-secondary);
  font-size: var(--q-body-size);
  line-height: 1.6;
}
.section-intro {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin-bottom: 13px;
}
.section-intro strong {
  color: var(--q-text-primary);
  font-size: 12px;
}
.section-intro span {
  color: var(--q-text-muted);
  font-size: 10px;
  line-height: 1.5;
}
.param-field {
  margin-bottom: 12px;
}
.param-field > label,
.output-label {
  display: block;
  margin-bottom: 5px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.param-field :deep(.ant-select),
.param-field :deep(.ant-input-number) {
  width: 100%;
}
.field-help {
  display: block;
  margin-top: 4px;
  color: var(--q-text-muted);
  font-size: 9px;
  line-height: 1.45;
}
.field-error {
  display: block;
  margin-top: 4px;
  color: var(--q-danger);
  font-size: 9px;
  line-height: 1.45;
}
.parameter-section-title {
  margin: 16px 0 10px;
  color: var(--q-text-primary);
  font-size: 11px;
  font-weight: 600;
}
.node-state-row,
.expose-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
  padding: 9px 10px;
  border: 1px solid var(--q-border);
  border-radius: 7px;
  background: var(--q-bg-surface);
}
.data-ref-card {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin-bottom: 14px;
  padding: 10px;
  border: 1px solid color-mix(in srgb, var(--q-node-input) 38%, var(--q-border));
  border-radius: 7px;
  background: color-mix(in srgb, var(--q-node-input) 8%, var(--q-bg-surface));
}
.data-ref-card strong {
  color: var(--q-text-primary);
  font-size: 11px;
}
.data-ref-card span {
  overflow: hidden;
  color: var(--q-node-input);
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.data-ref-card small {
  color: var(--q-text-muted);
  font-size: 9px;
  line-height: 1.45;
}
.layer-output-options {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 6px;
  align-items: center;
  margin: 7px 0 2px;
  color: var(--q-text-secondary);
  font-size: 10px;
}
.layer-output-options :deep(.ant-select) {
  min-width: 116px;
}
.node-state-row > span,
.expose-row > span {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.node-state-row strong,
.expose-row strong {
  color: var(--q-text-primary);
  font-size: 11px;
}
.node-state-row small,
.expose-row small {
  color: var(--q-text-muted);
  font-size: 9px;
}
.config-empty {
  padding: 24px 12px;
  border: 1px dashed var(--q-border);
  border-radius: 8px;
  color: var(--q-text-muted);
  text-align: center;
  font-size: 10px;
}
.output-intro {
  padding: 9px 10px;
  border-radius: 8px;
  background: var(--q-info-bg);
}
.output-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.output-card {
  padding: 11px;
  border: 1px solid var(--q-border);
  border-radius: 9px;
  background: var(--q-bg-surface);
}
.output-card-title {
  display: flex;
  align-items: flex-start;
  gap: 8px;
}
.port-dot {
  width: 9px;
  height: 9px;
  flex: 0 0 9px;
  margin-top: 4px;
  border: 2px solid var(--q-bg-surface);
  border-radius: 50%;
  background: var(--q-node-output);
  box-shadow: 0 0 0 1px var(--q-node-output);
}
.output-card-title div {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 3px;
}
.output-card-title strong {
  color: var(--q-text-primary);
  font-size: 11px;
}
.output-card-title small {
  color: var(--q-text-muted);
  font-size: 9px;
  line-height: 1.45;
}
.port-tags {
  display: flex;
  gap: 5px;
  margin: 9px 0;
}
.port-tags span {
  padding: 2px 6px;
  border-radius: 4px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: 9px;
}
.expose-row {
  margin: 10px 0 0;
  padding: 8px 0 0;
  border: 0;
  border-top: 1px solid var(--q-border);
  border-radius: 0;
  background: transparent;
}
.output-tip {
  margin-top: 10px;
  padding: 8px 9px;
  border-left: 2px solid var(--q-primary-hover);
  color: var(--q-text-muted);
  background: var(--q-info-bg);
  font-size: 9px;
  line-height: 1.55;
}
.output-errors {
  margin-top: 10px;
  padding: 8px 9px;
  border: 1px solid color-mix(in srgb, var(--q-danger) 35%, var(--q-border));
  border-radius: 7px;
  color: var(--q-danger);
  background: var(--q-danger-bg);
  font-size: 9px;
  line-height: 1.5;
}
.config-actions {
  display: flex;
  min-height: 56px;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 9px 12px;
  border-top: 1px solid var(--q-border);
  background: var(--q-bg-surface-raised);
  box-shadow: 0 -4px 12px color-mix(in srgb, var(--q-text-primary) 5%, transparent);
}
.config-actions > span {
  color: var(--q-text-muted);
  font-size: 9px;
}
.config-actions > div {
  display: flex;
  flex: 0 0 auto;
  gap: 7px;
}
.node-config :deep(.ant-tabs-tab) {
  padding: 8px 0;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.node-config :deep(.ant-tabs-tab-active .ant-tabs-tab-btn) {
  color: var(--q-primary-hover);
}
.node-config :deep(.ant-tabs-nav::before) {
  border-color: var(--q-border);
}
.empty-config {
  display: grid;
  height: 100%;
  place-content: center;
  color: var(--q-text-muted);
  text-align: center;
}
.empty-config span {
  color: var(--q-primary-hover);
  font-size: 36px;
}
.empty-config p {
  line-height: 1.8;
}
</style>
