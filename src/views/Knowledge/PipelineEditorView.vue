<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import { useKnowledgeStore } from '@/stores/knowledge'
import { useProjectStore } from '@/stores/project'
import {
  getKnowledgePipelineDefinition,
  getKnowledgePipelineNodeTypes,
  previewKnowledgePipelineDefinition,
  saveKnowledgePipelineDefinition,
  validateKnowledgePipelineDefinition,
  type KnowledgePipelineDefinition,
  type KnowledgePipelineNode,
  type KnowledgePipelineNodeType,
} from '@/services/knowledge.service'

const route = useRoute()
const router = useRouter()
const store = useKnowledgeStore()
const projectStore = useProjectStore()
const knowledgeId = computed(() => String(route.params.knowledgeId ?? ''))
const selected = computed(() => store.bases.find((item) => item.id === knowledgeId.value))
const definition = ref<KnowledgePipelineDefinition>({ schema_version: 1, revision: 1, status: 'draft', nodes: [], edges: [] })
const nodeTypes = ref<KnowledgePipelineNodeType[]>([])
const selectedNodeId = ref<string | null>(null)
const draggingType = ref<KnowledgePipelineNodeType | null>(null)
const connectingFrom = ref<string | null>(null)
const search = ref('')
const status = ref('')
const error = ref('')
const preview = ref<{ node: string; sample: string; generatedAt: string } | null>(null)
const saving = ref(false)
const canvas = ref<HTMLElement>()

const selectedNode = computed(() => definition.value.nodes.find((item) => item.id === selectedNodeId.value) ?? null)
const selectedType = computed(() => nodeTypes.value.find((item) => item.type === selectedNode.value?.type) ?? null)
const filteredTypes = computed(() =>
  nodeTypes.value.filter((item) => `${item.label} ${item.type}`.toLowerCase().includes(search.value.toLowerCase())),
)

const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T
const nodeName = (node: KnowledgePipelineNode): string => nodeTypes.value.find((item) => item.type === node.type)?.label ?? node.type
const nodeStyle = (node: KnowledgePipelineNode): Record<string, string> => ({ left: `${node.position.x}px`, top: `${node.position.y}px` })
const portPosition = (node: KnowledgePipelineNode | undefined, side: 'source' | 'target'): { x: number; y: number } => ({
  x: (node?.position.x ?? 0) + (side === 'source' ? 192 : 0),
  y: (node?.position.y ?? 0) + 48,
})

const newNode = (type: KnowledgePipelineNodeType, x: number, y: number): KnowledgePipelineNode => {
  const config: Record<string, unknown> = {}
  for (const [key, schema] of Object.entries(type.config_schema.properties ?? {}))
    if (schema.default !== undefined) config[key] = clone(schema.default)
  return {
    id: `node_${Date.now()}_${Math.random().toString(16).slice(2, 6)}`,
    type: type.type,
    version: type.version,
    config,
    position: { x, y },
  }
}

const addNode = (type: KnowledgePipelineNodeType, x = 80, y = 80): void => {
  definition.value.nodes.push(newNode(type, x, y))
  selectedNodeId.value = definition.value.nodes.at(-1)?.id ?? null
  status.value = '已添加节点，保存前可继续调整'
}
const onDrop = (event: DragEvent): void => {
  if (!draggingType.value || !canvas.value) return
  const rect = canvas.value.getBoundingClientRect()
  addNode(draggingType.value, Math.max(16, event.clientX - rect.left - 90), Math.max(16, event.clientY - rect.top - 24))
  draggingType.value = null
}
const selectNode = (node: KnowledgePipelineNode): void => {
  if (connectingFrom.value && connectingFrom.value !== node.id) {
    const source = definition.value.nodes.find((item) => item.id === connectingFrom.value)
    const target = node
    const sourceType = nodeTypes.value.find((item) => item.type === source?.type)
    const targetType = nodeTypes.value.find((item) => item.type === target.type)
    const output = sourceType?.outputs[0]
    const input = targetType?.inputs[0]
    if (source && output && input && output.type === input.type) {
      if (!definition.value.edges.some((edge) => edge.source === source.id && edge.target === target.id))
        definition.value.edges.push({ source: source.id, source_port: output.name, target: target.id, target_port: input.name })
      status.value = '已连接节点'
    } else status.value = `端口类型不兼容：${output?.type ?? '未知'} → ${input?.type ?? '未知'}`
    connectingFrom.value = null
  }
  selectedNodeId.value = node.id
}
const startConnect = (node: KnowledgePipelineNode, event: MouseEvent): void => {
  event.stopPropagation()
  connectingFrom.value = connectingFrom.value === node.id ? null : node.id
  status.value = connectingFrom.value ? '请选择目标节点完成连线' : ''
}
const removeNode = (): void => {
  if (!selectedNodeId.value) return
  const id = selectedNodeId.value
  definition.value.nodes = definition.value.nodes.filter((item) => item.id !== id)
  definition.value.edges = definition.value.edges.filter((edge) => edge.source !== id && edge.target !== id)
  selectedNodeId.value = null
}
const updateConfig = (key: string, value: unknown): void => {
  if (selectedNode.value) selectedNode.value.config[key] = value
}
const updateArrayConfig = (key: string, raw: string): void => {
  if (!selectedNode.value) return
  try {
    const parsed = JSON.parse(raw)
    selectedNode.value.config[key] = Array.isArray(parsed)
      ? parsed
      : raw
          .split(',')
          .map((item) => item.trim())
          .filter(Boolean)
  } catch {
    selectedNode.value.config[key] = raw
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean)
  }
}
const valueFor = (schema: Record<string, unknown>, value: unknown): string | number | boolean =>
  (value ?? schema.default ?? '') as string | number | boolean
const validate = async (): Promise<boolean> => {
  const result = await validateKnowledgePipelineDefinition(definition.value)
  status.value = result.valid
    ? '校验通过，可以保存或预览'
    : `校验失败：${result.issues.map((item) => String(item.message ?? item.code ?? '未知错误')).join('；')}`
  return result.valid
}
const save = async (): Promise<void> => {
  if (!knowledgeId.value || saving.value || !(await validate())) return
  saving.value = true
  error.value = ''
  try {
    definition.value = await saveKnowledgePipelineDefinition(knowledgeId.value, definition.value, definition.value.revision)
    status.value = `草稿已保存（修订 ${definition.value.revision}）`
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '保存失败'
  } finally {
    saving.value = false
  }
}
const runPreview = async (): Promise<void> => {
  if (!(await validate())) return
  try {
    const result = await previewKnowledgePipelineDefinition(definition.value, selectedNodeId.value)
    preview.value = {
      node: selectedNode.value ? nodeName(selectedNode.value) : '全流程',
      sample: `样本约 ${result.estimated_tokens} tokens，预计 ${result.estimated_chunks} 个分块；index_written=${result.index_written}`,
      generatedAt: new Date().toLocaleString(),
    }
    status.value = '预览完成：结果未进入知识库检索'
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '预览失败'
  }
}
const load = async (): Promise<void> => {
  try {
    if (!projectStore.loaded) await projectStore.loadProjects()
    await store.load(projectStore.currentProject?.id)
    nodeTypes.value = await getKnowledgePipelineNodeTypes()
    definition.value = await getKnowledgePipelineDefinition(knowledgeId.value)
    if (!definition.value.nodes.length && nodeTypes.value.length) addNode(nodeTypes.value[0])
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : 'Pipeline 加载失败'
  }
}
onMounted(() => void load())
</script>

<template>
  <AppLayout>
    <div class="pipeline-editor-page">
      <header class="pipeline-editor-header">
        <div>
          <button class="link-button" type="button" @click="router.push(`/knowledge/${knowledgeId}/pipeline`)">← 返回知识库</button>
          <h1>{{ selected?.name ?? '知识库' }} · 处理流程</h1>
          <p>草稿修订 {{ definition.revision }} · 保存、预览、构建和发布彼此独立</p>
        </div>
        <div class="pipeline-actions">
          <button type="button" @click="validate">校验</button><button type="button" @click="runPreview">预览</button
          ><button type="button" :disabled="saving" @click="save">{{ saving ? '保存中…' : '保存草稿' }}</button>
        </div>
      </header>
      <div v-if="error" class="pipeline-error">{{ error }}</div>
      <div v-if="status" class="pipeline-status">{{ status }}</div>
      <main class="pipeline-editor-layout">
        <aside class="node-library">
          <h2>节点库</h2>
          <input v-model="search" placeholder="搜索节点" />
          <p class="hint">拖入画布，或点击添加。节点来自服务端注册表。</p>
          <section v-for="group in [...new Set(filteredTypes.map((item) => item.category))]" :key="group">
            <h3>{{ group }}</h3>
            <button
              v-for="item in filteredTypes.filter((candidate) => candidate.category === group)"
              :key="item.type"
              class="library-node"
              draggable="true"
              @dragstart="draggingType = item"
              @dblclick="addNode(item)"
            >
              <strong>{{ item.label }}</strong
              ><small>{{ item.type }} · {{ item.version }}</small>
            </button>
          </section>
        </aside>
        <section ref="canvas" class="pipeline-canvas" @dragover.prevent @drop="onDrop" @click="selectedNodeId = null">
          <svg class="pipeline-edges" aria-hidden="true">
            <line
              v-for="(edge, index) in definition.edges"
              :key="`${edge.source}-${edge.target}-${index}`"
              :x1="
                portPosition(
                  definition.nodes.find((item) => item.id === edge.source)!,
                  'source',
                ).x
              "
              :y1="
                portPosition(
                  definition.nodes.find((item) => item.id === edge.source)!,
                  'source',
                ).y
              "
              :x2="
                portPosition(
                  definition.nodes.find((item) => item.id === edge.target)!,
                  'target',
                ).x
              "
              :y2="
                portPosition(
                  definition.nodes.find((item) => item.id === edge.target)!,
                  'target',
                ).y
              "
            />
          </svg>
          <div v-if="!definition.nodes.length" class="canvas-empty">从左侧拖入第一个节点</div>
          <article
            v-for="node in definition.nodes"
            :key="node.id"
            class="pipeline-node"
            :class="{ active: node.id === selectedNodeId, connecting: node.id === connectingFrom }"
            :style="nodeStyle(node)"
            @click.stop="selectNode(node)"
          >
            <span class="node-port target" />
            <div>
              <strong>{{ nodeName(node) }}</strong
              ><small>{{ node.type }}</small>
            </div>
            <button class="node-connect" type="button" title="开始连线" @click="startConnect(node, $event)">●</button
            ><span class="node-port source" />
          </article>
        </section>
        <aside class="node-settings">
          <div class="settings-title">
            <h2>节点设置</h2>
            <button v-if="selectedNode" type="button" class="danger-link" @click="removeNode">删除节点</button>
          </div>
          <div v-if="!selectedNode" class="settings-empty">选择画布节点查看参数。<br />参数表单由服务端 JSON Schema 驱动。</div>
          <template v-else
            ><h3>{{ nodeName(selectedNode) }}</h3>
            <p class="hint">{{ selectedNode.type }} · {{ selectedNode.version }}</p>
            <label v-for="(schema, key) in selectedType?.config_schema.properties ?? {}" :key="key"
              >{{ key
              }}<input
                v-if="schema.type === 'string'"
                :value="valueFor(schema, selectedNode.config[key])"
                @input="updateConfig(String(key), ($event.target as HTMLInputElement).value)" /><input
                v-else-if="schema.type === 'integer' || schema.type === 'number'"
                type="number"
                :value="valueFor(schema, selectedNode.config[key])"
                @input="updateConfig(String(key), Number(($event.target as HTMLInputElement).value))" /><textarea
                v-else-if="schema.type === 'array'"
                rows="3"
                :value="JSON.stringify(selectedNode.config[key] ?? schema.default ?? [])"
                @input="updateArrayConfig(String(key), ($event.target as HTMLTextAreaElement).value)" /><input
                v-else
                type="checkbox"
                :checked="Boolean(valueFor(schema, selectedNode.config[key]))"
                @change="updateConfig(String(key), ($event.target as HTMLInputElement).checked)"
            /></label>
            <div class="port-summary">
              <strong>输入 / 输出</strong
              ><span v-for="port in selectedType?.inputs ?? []" :key="`in-${port.name}`">← {{ port.name }}: {{ port.type }}</span
              ><span v-for="port in selectedType?.outputs ?? []" :key="`out-${port.name}`">→ {{ port.name }}: {{ port.type }}</span>
            </div></template
          >
        </aside>
      </main>
      <footer class="pipeline-preview">
        <div>
          <strong>输入样本 / 节点输出预览</strong><span v-if="preview">{{ preview.node }} · {{ preview.generatedAt }}</span
          ><span v-else>尚未执行预览</span>
        </div>
        <p>{{ preview?.sample ?? '预览结果具有有效期，不会污染当前已发布版本。' }}</p>
      </footer>
    </div>
  </AppLayout>
</template>

<style scoped>
.pipeline-editor-page {
  min-height: calc(100vh - 64px);
  padding: 28px 32px;
  background: #f4f8fe;
  color: #1f314a;
}
.pipeline-editor-header {
  display: flex;
  justify-content: space-between;
  gap: 24px;
  align-items: flex-start;
  margin-bottom: 16px;
}
.pipeline-editor-header h1 {
  margin: 8px 0 4px;
  font-size: 25px;
}
.pipeline-editor-header p,
.hint {
  color: #70819a;
  font-size: 12px;
}
.link-button,
.danger-link {
  border: 0;
  background: transparent;
  color: #2675dd;
  cursor: pointer;
}
.danger-link {
  color: #cf3e49;
}
.pipeline-actions {
  display: flex;
  gap: 8px;
}
.pipeline-actions button {
  border: 1px solid #c6d5e9;
  border-radius: 6px;
  background: #fff;
  padding: 8px 14px;
  cursor: pointer;
}
.pipeline-actions button:last-child {
  background: #2675dd;
  border-color: #2675dd;
  color: #fff;
}
.pipeline-actions button:disabled {
  opacity: 0.6;
}
.pipeline-status,
.pipeline-error {
  margin: 8px 0;
  padding: 10px 14px;
  border-radius: 7px;
  background: #eaf3ff;
  color: #2d66ad;
}
.pipeline-error {
  background: #fff0f0;
  color: #bc3240;
}
.pipeline-editor-layout {
  display: grid;
  grid-template-columns: 248px minmax(520px, 1fr) 340px;
  height: 610px;
  border: 1px solid #d5e1f1;
  border-radius: 10px;
  overflow: hidden;
  background: #fff;
  box-shadow: 0 8px 28px #30558412;
}
.node-library,
.node-settings {
  padding: 16px;
  overflow: auto;
  background: #fff;
}
.node-library {
  border-right: 1px solid #e2eaf4;
}
.node-settings {
  border-left: 1px solid #e2eaf4;
}
.node-library h2,
.node-settings h2 {
  font-size: 16px;
  margin: 0 0 12px;
}
.node-library input {
  width: 100%;
  box-sizing: border-box;
  padding: 8px;
  border: 1px solid #d4deeb;
  border-radius: 5px;
}
.node-library h3 {
  margin: 18px 0 8px;
  color: #8697ad;
  font-size: 12px;
  text-transform: uppercase;
}
.library-node {
  display: block;
  width: 100%;
  text-align: left;
  margin: 6px 0;
  padding: 9px 10px;
  border: 1px solid #dce7f4;
  border-radius: 7px;
  background: #f9fbff;
  cursor: grab;
}
.library-node:hover {
  border-color: #6aa5ef;
  background: #edf5ff;
}
.library-node strong,
.library-node small {
  display: block;
}
.library-node small {
  color: #8a9bb1;
  margin-top: 4px;
  font-size: 11px;
}
.pipeline-canvas {
  position: relative;
  overflow: auto;
  min-width: 0;
  background-color: #fbfdff;
  background-image: linear-gradient(#eaf0f8 1px, transparent 1px), linear-gradient(90deg, #eaf0f8 1px, transparent 1px);
  background-size: 24px 24px;
}
.pipeline-edges {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
.pipeline-edges line {
  stroke: #7aa8df;
  stroke-width: 2;
}
.pipeline-node {
  position: absolute;
  display: flex;
  align-items: center;
  width: 192px;
  min-height: 48px;
  padding: 0 10px 0 18px;
  box-sizing: border-box;
  border: 1px solid #c9d8eb;
  border-left: 3px solid #5998e7;
  border-radius: 7px;
  background: #fff;
  box-shadow: 0 4px 12px #234d7820;
  cursor: pointer;
}
.pipeline-node.active {
  border-color: #2779dc;
  box-shadow: 0 0 0 2px #2779dc33;
}
.pipeline-node.connecting {
  border-color: #df9b24;
}
.pipeline-node strong,
.pipeline-node small {
  display: block;
}
.pipeline-node small {
  color: #8495aa;
  font-size: 10px;
  margin-top: 3px;
}
.node-port {
  position: absolute;
  width: 8px;
  height: 8px;
  border: 2px solid #fff;
  border-radius: 50%;
  background: #3d8be6;
  box-shadow: 0 0 0 1px #3d8be6;
}
.node-port.target {
  left: -6px;
}
.node-port.source {
  right: -6px;
}
.node-connect {
  margin-left: auto;
  border: 0;
  background: transparent;
  color: #4e9be9;
  cursor: crosshair;
}
.canvas-empty {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  color: #9aacbf;
}
.settings-title {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.settings-empty {
  color: #8294aa;
  line-height: 1.8;
  font-size: 13px;
}
.node-settings h3 {
  margin: 14px 0 4px;
}
.node-settings label {
  display: block;
  margin: 14px 0;
  color: #52657e;
  font-size: 12px;
}
.node-settings label input:not([type='checkbox']) {
  display: block;
  width: 100%;
  box-sizing: border-box;
  margin-top: 6px;
  padding: 8px;
  border: 1px solid #d4deeb;
  border-radius: 5px;
}
.node-settings label input[type='checkbox'] {
  margin: 7px;
}
.port-summary {
  display: grid;
  gap: 5px;
  padding: 10px;
  border-radius: 6px;
  background: #f3f7fc;
  color: #647791;
  font-size: 11px;
}
.pipeline-preview {
  margin-top: 14px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 14px 18px;
  background: #fff;
  border: 1px solid #d5e1f1;
  border-radius: 8px;
}
.pipeline-preview div,
.pipeline-preview p {
  margin: 0;
}
.pipeline-preview span {
  margin-left: 14px;
  color: #8395ac;
  font-size: 12px;
}
.pipeline-preview p {
  color: #6d7f96;
  font-size: 12px;
}
@media (max-width: 1100px) {
  .pipeline-editor-layout {
    grid-template-columns: 210px minmax(420px, 1fr) 290px;
  }
}
.pipeline-editor-page button:focus-visible,
.pipeline-editor-page input:focus-visible {
  outline: 2px solid #79aef0;
  outline-offset: 1px;
}
</style>
