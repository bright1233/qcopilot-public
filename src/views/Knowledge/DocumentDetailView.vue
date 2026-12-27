<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeftOutlined,
  DeleteOutlined,
  EditOutlined,
  FileTextOutlined,
  PauseOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
  SaveOutlined,
} from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import { useKnowledgeStore } from '@/stores/knowledge'
import {
  createKnowledgeSegment,
  deleteKnowledgeSegment,
  getKnowledgeDocumentMetadata,
  getKnowledgeMetadataFields,
  getKnowledgeSegments,
  reindexKnowledgeDocument,
  updateKnowledgeDocument,
  updateKnowledgeDocumentMetadata,
  updateKnowledgeSegment,
  waitForKnowledgePipelineRun,
  type KnowledgeSegment,
} from '@/services/knowledge.service'

const route = useRoute()
const router = useRouter()
const store = useKnowledgeStore()
const knowledgeId = String(route.params.knowledgeId ?? '')
const documentId = String(route.params.documentId ?? '')
const segments = ref<KnowledgeSegment[]>([])
const loading = ref(false)
const saving = ref(false)
const actionLoading = ref(false)
const metadataSaving = ref(false)
const error = ref('')
const editingId = ref<string | null>(null)
const editor = ref({ content: '', answer: '', keywords: '' })
const showNew = ref(false)
const metadataFields = ref<Awaited<ReturnType<typeof getKnowledgeMetadataFields>>>([])
const metadataDraft = ref<Record<string, string>>({})

const document = computed(() => store.documents.find((item) => item.id === documentId))
const dataset = computed(() => store.bases.find((item) => item.id === knowledgeId))
const needsReview = computed(
  () =>
    document.value?.displayStatus === 'waiting_review' || segments.value.some((item) => item.enabled && item.embedding_status !== 'ready'),
)

const load = async (): Promise<void> => {
  loading.value = true
  error.value = ''
  try {
    if (!store.loaded) await store.load()
    const [loadedSegments, fields, values] = await Promise.all([
      getKnowledgeSegments(knowledgeId, documentId),
      getKnowledgeMetadataFields(knowledgeId),
      getKnowledgeDocumentMetadata(knowledgeId, documentId),
    ])
    segments.value = loadedSegments
    metadataFields.value = fields
    metadataDraft.value = Object.fromEntries(fields.map((field) => [field.name, formatMetadataValue(values.values[field.name])]))
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '文档分段加载失败'
  } finally {
    loading.value = false
  }
}

const formatMetadataValue = (value: unknown): string => {
  if (value === undefined || value === null) return ''
  return typeof value === 'string' ? value : JSON.stringify(value)
}

const parseMetadataValue = (value: string): unknown => {
  const trimmed = value.trim()
  if (!trimmed) return null
  try {
    return JSON.parse(trimmed)
  } catch {
    return trimmed
  }
}

const startEdit = (segment: KnowledgeSegment): void => {
  editingId.value = segment.id
  editor.value = { content: segment.content, answer: segment.answer ?? '', keywords: segment.keywords.join(', ') }
}
const cancelEdit = (): void => {
  editingId.value = null
  showNew.value = false
  editor.value = { content: '', answer: '', keywords: '' }
}
const openNewEditor = (): void => {
  showNew.value = true
  editingId.value = null
  editor.value = { content: '', answer: '', keywords: '' }
}
const save = async (): Promise<void> => {
  if (!editor.value.content.trim()) return
  saving.value = true
  error.value = ''
  try {
    const keywords = editor.value.keywords
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean)
    if (editingId.value) {
      const updated = await updateKnowledgeSegment(knowledgeId, documentId, editingId.value, {
        content: editor.value.content,
        answer: editor.value.answer || null,
        keywords,
      })
      const index = segments.value.findIndex((item) => item.id === updated.id)
      if (index >= 0) segments.value[index] = updated
    } else {
      const created = await createKnowledgeSegment(knowledgeId, documentId, {
        content: editor.value.content,
        answer: editor.value.answer || null,
        keywords,
      })
      segments.value.push(created)
    }
    cancelEdit()
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '分段保存失败'
  } finally {
    saving.value = false
  }
}
const remove = async (segment: KnowledgeSegment): Promise<void> => {
  if (!window.confirm('确定删除这个分段吗？')) return
  try {
    await deleteKnowledgeSegment(knowledgeId, documentId, segment.id)
    segments.value = segments.value.filter((item) => item.id !== segment.id)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '分段删除失败'
  }
}

const replaceDocument = (updated: Awaited<ReturnType<typeof updateKnowledgeDocument>>): void => {
  if (!updated) return
  const index = store.documents.findIndex((item) => item.id === updated.id)
  if (index >= 0) store.documents[index] = updated
}

const updateDocumentState = async (payload: {
  name?: string
  enabled?: boolean
  archived?: boolean
  is_paused?: boolean
}): Promise<void> => {
  actionLoading.value = true
  error.value = ''
  try {
    replaceDocument(await updateKnowledgeDocument(knowledgeId, documentId, payload))
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '文档状态更新失败'
  } finally {
    actionLoading.value = false
  }
}

const rename = async (): Promise<void> => {
  const currentName = document.value?.name ?? ''
  const nextName = window.prompt('请输入新的文档名称', currentName)?.trim()
  if (!nextName || nextName === currentName) return
  await updateDocumentState({ name: nextName })
}

const reindex = async (): Promise<void> => {
  actionLoading.value = true
  error.value = ''
  try {
    const result = await reindexKnowledgeDocument(knowledgeId, documentId, { asyncIngest: true })
    const finished = result?.pipeline_run_id ? await waitForKnowledgePipelineRun(knowledgeId, result.pipeline_run_id) : null
    await store.loadDetails(knowledgeId)
    await load()
    if (finished?.status === 'failed' || finished?.status === 'cancelled') {
      throw new Error(finished.error || '文档重建索引失败，请在运行记录中重试')
    }
    if (finished?.status === 'waiting_review') {
      await router.push(`/knowledge/${knowledgeId}/documents/${documentId}/chunks/review`)
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '文档重建索引失败'
  } finally {
    actionLoading.value = false
  }
}

const saveMetadata = async (): Promise<void> => {
  metadataSaving.value = true
  error.value = ''
  try {
    const values = Object.fromEntries(
      metadataFields.value.map((field) => [field.name, parseMetadataValue(metadataDraft.value[field.name] ?? '')]),
    )
    await updateKnowledgeDocumentMetadata(knowledgeId, documentId, values)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '文档元数据保存失败'
  } finally {
    metadataSaving.value = false
  }
}

onMounted(() => void load())
</script>

<template>
  <AppLayout>
    <div class="dify-document-page">
      <header class="dify-document-header">
        <button class="dify-back" type="button" @click="router.push(`/knowledge/${knowledgeId}/documents`)">
          <ArrowLeftOutlined />返回文档
        </button>
        <div class="dify-document-title">
          <span class="dify-file-icon"><FileTextOutlined /></span>
          <div>
            <h1>{{ document?.name || '文档详情' }}</h1>
            <p>{{ dataset?.name || '知识库' }} · {{ document?.type || 'Document' }}</p>
          </div>
        </div>
        <div class="dify-document-status">{{ document?.displayStatus || document?.status || '处理中' }}</div>
        <div class="dify-document-actions">
          <button class="dify-secondary-button" type="button" :disabled="actionLoading" @click="rename"><EditOutlined />重命名</button>
          <button
            class="dify-secondary-button"
            type="button"
            :disabled="actionLoading"
            @click="updateDocumentState({ enabled: !(document?.enabled ?? true) })"
          >
            {{ document?.enabled === false ? '启用' : '停用' }}</button
          ><button
            class="dify-secondary-button"
            type="button"
            :disabled="actionLoading"
            @click="updateDocumentState({ is_paused: !(document?.isPaused ?? false) })"
          >
            <PlayCircleOutlined v-if="document?.isPaused" /><PauseOutlined v-else />{{ document?.isPaused ? '恢复' : '暂停' }}</button
          ><button
            v-if="needsReview"
            class="dify-primary-button"
            type="button"
            @click="router.push(`/knowledge/${knowledgeId}/documents/${documentId}/chunks/review`)"
          >
            审阅分块</button
          ><button class="dify-secondary-button" type="button" :disabled="actionLoading" @click="reindex"><ReloadOutlined />重建</button>
          ><button
            class="dify-secondary-button"
            type="button"
            :disabled="actionLoading || document?.archived"
            @click="updateDocumentState({ archived: true, enabled: false })"
          >
            归档
          </button>
        </div>
      </header>
      <p v-if="error" class="dify-alert">{{ error }}</p>
      <div class="dify-document-layout">
        <main class="dify-segment-main">
          <div class="dify-section-header">
            <div>
              <h2>分段</h2>
              <p>分段是知识库检索和生成上下文的基本单元。</p>
            </div>
            <button class="dify-primary-button" type="button" @click="openNewEditor"><PlusOutlined />新增分段</button>
          </div>
          <div v-if="loading" class="dify-state">正在加载分段…</div>
          <div v-else-if="!segments.length" class="dify-empty">
            <FileTextOutlined />
            <p>当前文档还没有可编辑的分段。</p>
          </div>
          <article v-for="segment in segments" :key="segment.id" class="dify-segment-card">
            <div class="dify-segment-head">
              <span>分段 {{ segment.position }}</span
              ><span>{{ segment.token_count }} Tokens</span
              ><span :class="segment.enabled ? 'enabled' : 'disabled'">{{ segment.enabled ? '已启用' : '已禁用' }}</span>
              <div>
                <button type="button" title="编辑" @click="startEdit(segment)"><EditOutlined /></button
                ><button type="button" title="删除" @click="remove(segment)"><DeleteOutlined /></button>
              </div>
            </div>
            <p class="dify-segment-content">{{ segment.content }}</p>
            <div v-if="segment.answer" class="dify-answer"><small>Answer</small>{{ segment.answer }}</div>
            <div class="dify-segment-footer">
              <span>{{ segment.heading_path.join(' / ') || '无标题路径' }}</span
              ><span>{{ segment.page_start ? `P.${segment.page_start}` : '无页码' }}</span
              ><span>{{ segment.embedding_status === 'ready' ? '已向量化' : '待索引' }}</span>
            </div>
          </article>
        </main>
        <aside class="dify-document-sidebar">
          <h3>文档信息</h3>
          <dl>
            <dt>文件名</dt>
            <dd>{{ document?.name || '—' }}</dd>
            <dt>文件类型</dt>
            <dd>{{ document?.type || '—' }}</dd>
            <dt>页数</dt>
            <dd>{{ document?.pages || '—' }}</dd>
            <dt>分段数量</dt>
            <dd>{{ segments.length }}</dd>
            <dt>上传时间</dt>
            <dd>{{ document?.uploadedAt || '—' }}</dd>
            <dt>Token 数</dt>
            <dd>{{ document?.tokenCount || '—' }}</dd>
          </dl>
          <div class="dify-sidebar-divider" />
          <div class="dify-sidebar-title">
            <h3>元数据</h3>
            <button class="dify-link-button" type="button" :disabled="metadataSaving" @click="saveMetadata">
              {{ metadataSaving ? '保存中…' : '保存' }}
            </button>
          </div>
          <div v-if="!metadataFields.length" class="dify-muted">暂无自定义字段。</div>
          <label v-for="field in metadataFields" :key="field.id" class="dify-metadata-field"
            >{{ field.name }}<input v-model="metadataDraft[field.name]" :placeholder="field.description || `输入${field.name}`"
          /></label>
        </aside>
      </div>
      <div v-if="showNew || editingId" class="dify-editor-overlay">
        <section class="dify-editor">
          <header>
            <h2>{{ editingId ? '编辑分段' : '新增分段' }}</h2>
            <button type="button" @click="cancelEdit">×</button>
          </header>
          <label>内容<textarea v-model="editor.content" rows="12" placeholder="输入分段内容" /></label
          ><label>答案（可选）<textarea v-model="editor.answer" rows="4" placeholder="为问答模式补充答案" /></label
          ><label>关键词（逗号分隔）<input v-model="editor.keywords" placeholder="例如：控矿因素, 构造" /></label>
          <footer>
            <button class="dify-secondary-button" type="button" @click="cancelEdit">取消</button
            ><button class="dify-primary-button" type="button" :disabled="saving || !editor.content.trim()" @click="save">
              <SaveOutlined />{{ saving ? '保存中…' : '保存分段' }}
            </button>
          </footer>
        </section>
      </div>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.dify-document-page {
  height: 100%;
  overflow: auto;
  color: var(--q-kb-text);
  background: var(--q-kb-page);
}
.dify-document-header {
  display: flex;
  align-items: center;
  gap: 20px;
  min-height: 78px;
  padding: 18px var(--q-kb-page-gutter);
  border-bottom: 1px solid var(--q-kb-border);
  background: var(--q-kb-surface);
}
.dify-back {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0;
  border: 0;
  color: var(--q-kb-text-secondary);
  background: transparent;
  font-size: 12px;
  cursor: pointer;
}
.dify-document-title {
  display: flex;
  align-items: center;
  gap: 12px;
  flex: 1;
  min-width: 0;
}
.dify-file-icon {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border-radius: 7px;
  color: var(--q-kb-primary);
  background: var(--q-kb-primary-soft);
}
h1 {
  margin: 0 0 4px;
  color: var(--q-kb-heading);
  font-size: 17px;
}
.dify-document-title p {
  margin: 0;
  color: var(--q-kb-text-secondary);
  font-size: var(--q-meta-size);
}
.dify-document-status {
  padding: 4px 8px;
  border-radius: 4px;
  color: var(--q-kb-success);
  background: var(--q-kb-success-bg);
  font-size: var(--q-meta-size);
}
.dify-document-actions {
  display: flex;
  align-items: center;
  gap: 7px;
}
.dify-document-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 300px;
  gap: 24px;
  width: min(calc(100% - 48px), var(--q-kb-content-max));
  max-width: var(--q-kb-content-max);
  margin: 0 auto;
  padding: 28px 0 48px;
}
.dify-segment-main {
  min-width: 0;
}
.dify-section-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
}
h2 {
  margin: 0 0 5px;
  color: var(--q-kb-heading);
  font-size: 20px;
}
.dify-section-header p {
  margin: 0;
  color: var(--q-kb-text-secondary);
  font-size: 12px;
}
.dify-primary-button,
.dify-secondary-button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-height: 34px;
  padding: 0 12px;
  border-radius: 6px;
  font-size: 12px;
  cursor: pointer;
}
.dify-primary-button {
  border: 1px solid var(--q-kb-primary);
  color: var(--q-kb-on-primary);
  background: var(--q-kb-primary);
}
.dify-primary-button:disabled {
  border-color: var(--q-kb-border-strong);
  color: var(--q-kb-text-muted);
  background: var(--q-kb-border);
}
.dify-secondary-button {
  border: 1px solid var(--q-kb-border-strong);
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
}
.dify-segment-card,
.dify-document-sidebar {
  border: 1px solid var(--q-kb-border);
  border-radius: 10px;
  background: var(--q-kb-surface);
  box-shadow: 0 1px 2px var(--q-kb-shadow-color);
}
.dify-segment-card {
  margin-bottom: 12px;
  padding: 16px 18px;
}
.dify-segment-card:hover {
  border-color: var(--q-kb-border-strong);
  box-shadow: 0 8px 24px var(--q-kb-shadow-hover-color);
}
.dify-segment-head {
  display: flex;
  align-items: center;
  gap: 12px;
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
}
.dify-segment-head > span:nth-child(3) {
  color: var(--q-kb-success);
}
.dify-segment-head > span.disabled {
  color: var(--q-kb-error);
}
.dify-segment-head > div {
  display: flex;
  gap: 3px;
  margin-left: auto;
}
.dify-segment-head button {
  display: grid;
  width: 26px;
  height: 26px;
  place-items: center;
  border: 0;
  border-radius: 4px;
  color: var(--q-kb-text-muted);
  background: transparent;
  cursor: pointer;
}
.dify-segment-head button:hover {
  color: var(--q-kb-text);
  background: var(--q-kb-surface-subtle);
}
.dify-segment-content {
  margin: 14px 0;
  color: var(--q-kb-text);
  font-size: 14px;
  line-height: 1.8;
  white-space: pre-wrap;
}
.dify-answer {
  margin-bottom: 12px;
  padding: 9px 10px;
  border-radius: 5px;
  color: var(--q-kb-text);
  background: var(--q-kb-surface-soft);
  font-size: 12px;
  white-space: pre-wrap;
}
.dify-answer small {
  display: block;
  margin-bottom: 4px;
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
}
.dify-segment-footer {
  display: flex;
  gap: 14px;
  padding-top: 10px;
  border-top: 1px solid var(--q-kb-surface-subtle);
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
}
.dify-document-sidebar {
  align-self: start;
  position: sticky;
  top: 16px;
  padding: 18px;
}
.dify-document-sidebar h3 {
  margin: 0 0 14px;
  color: var(--q-kb-text);
  font-size: 13px;
}
.dify-sidebar-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.dify-sidebar-title h3 {
  margin-bottom: 0;
}
.dify-metadata-field {
  display: block;
  margin-top: 13px;
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
}
.dify-metadata-field input {
  display: block;
  width: 100%;
  margin-top: 5px;
  padding: 7px 8px;
  border: 1px solid var(--q-kb-border-strong);
  border-radius: 5px;
  outline: 0;
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
  font-size: var(--q-meta-size);
}
dl {
  margin: 0;
}
dt {
  margin-top: 13px;
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
}
dd {
  overflow: hidden;
  margin: 4px 0 0;
  color: var(--q-kb-text);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dify-sidebar-divider {
  height: 1px;
  margin: 22px 0;
  background: var(--q-kb-border);
}
.dify-muted {
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
  line-height: 1.6;
}
.dify-state,
.dify-empty {
  padding: 55px 20px;
  color: var(--q-kb-text-muted);
  text-align: center;
}
.dify-empty .anticon {
  font-size: 26px;
}
.dify-empty p {
  margin-top: 10px;
  font-size: 12px;
}
.dify-editor-overlay {
  position: fixed;
  z-index: 50;
  inset: 0;
  display: grid;
  place-items: center;
  padding: 24px;
  background: var(--q-kb-overlay);
}
.dify-editor {
  width: min(680px, 100%);
  padding: 22px;
  border: 1px solid var(--q-kb-border);
  border-radius: 10px;
  background: var(--q-kb-surface);
  box-shadow: 0 20px 40px var(--q-kb-shadow-modal-color);
}
.dify-editor header,
.dify-editor footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.dify-editor header {
  margin-bottom: 18px;
}
.dify-editor header h2 {
  margin: 0;
  font-size: 17px;
}
.dify-editor header button {
  border: 0;
  color: var(--q-kb-text-muted);
  background: transparent;
  font-size: 24px;
  cursor: pointer;
}
label {
  display: block;
  margin-top: 14px;
  color: var(--q-kb-text);
  font-size: var(--q-meta-size);
  font-weight: 500;
}
.dify-editor label:first-of-type {
  margin-top: 0;
}
label textarea,
label input {
  display: block;
  width: 100%;
  margin-top: 7px;
  padding: 9px 10px;
  border: 1px solid var(--q-kb-border-strong);
  border-radius: 5px;
  outline: 0;
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
  font-size: 12px;
  resize: vertical;
}
.dify-editor footer {
  justify-content: flex-end;
  gap: 8px;
  margin-top: 20px;
}
.dify-alert {
  width: min(calc(100% - 48px), var(--q-kb-content-max));
  max-width: var(--q-kb-content-max);
  margin: 16px auto 0;
  padding: 10px 12px;
  border: 1px solid var(--q-kb-error-border);
  border-radius: 6px;
  color: var(--q-kb-error);
  background: var(--q-kb-error-bg);
  font-size: 12px;
}
@media (max-width: 800px) {
  .dify-document-header {
    flex-wrap: wrap;
    padding: 16px;
    gap: 12px;
  }
  .dify-document-title {
    order: 2;
    flex-basis: calc(100% - 8px);
  }
  .dify-document-status {
    margin-left: auto;
  }
  .dify-document-actions {
    width: 100%;
    justify-content: flex-end;
  }
  .dify-document-layout {
    grid-template-columns: 1fr;
    width: calc(100% - 32px);
    padding: 22px 0 40px;
  }
  .dify-alert {
    width: calc(100% - 32px);
    margin: 12px auto 0;
  }
}
@media (min-width: 801px) and (max-width: 1120px) {
  .dify-document-header {
    padding-left: 24px;
    padding-right: 24px;
  }
  .dify-document-actions {
    flex-wrap: wrap;
    justify-content: flex-end;
  }
  .dify-document-layout {
    width: calc(100% - 48px);
    padding-left: 0;
    padding-right: 0;
  }
}
</style>
