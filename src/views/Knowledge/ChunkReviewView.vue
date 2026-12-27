<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeftOutlined,
  CheckCircleOutlined,
  EditOutlined,
  FileTextOutlined,
  FilterOutlined,
  PlusOutlined,
  ReloadOutlined,
  SaveOutlined,
  StopOutlined,
} from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import VirtualList from '@/components/common/VirtualList.vue'
import { useKnowledgeStore } from '@/stores/knowledge'
import {
  confirmKnowledgeChunkReview,
  createKnowledgeSegment,
  deleteKnowledgeSegment,
  getKnowledgeSegments,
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
const selectedId = ref<string | null>(null)
const query = ref('')
const statusFilter = ref<'all' | 'enabled' | 'disabled' | 'pending'>('all')
const loading = ref(false)
const saving = ref(false)
const continuing = ref(false)
const error = ref('')
const dirty = ref(false)
const editor = ref({ content: '', answer: '', keywords: '', headingPath: '', metadata: '{}' })

const document = computed(() => store.documents.find((item) => item.id === documentId))
const selected = computed(() => segments.value.find((item) => item.id === selectedId.value) ?? null)
const filtered = computed(() => {
  const normalized = query.value.trim().toLowerCase()
  return segments.value.filter((segment) => {
    const text = `${segment.content} ${segment.heading_path.join(' ')}`.toLowerCase()
    const matchesQuery = !normalized || text.includes(normalized)
    const matchesStatus =
      statusFilter.value === 'all' ||
      (statusFilter.value === 'enabled' && segment.enabled) ||
      (statusFilter.value === 'disabled' && !segment.enabled) ||
      (statusFilter.value === 'pending' && segment.embedding_status !== 'ready')
    return matchesQuery && matchesStatus
  })
})
const enabledCount = computed(() => segments.value.filter((item) => item.enabled).length)
const changedCount = computed(() => segments.value.filter((item) => item.embedding_status !== 'ready').length)
const isReviewRequired = computed(() => document.value?.displayStatus === 'waiting_review' || changedCount.value > 0)
const returnTo = computed(() => String(route.query.returnTo ?? ''))

const load = async (): Promise<void> => {
  loading.value = true
  error.value = ''
  try {
    if (!store.loaded) await store.load()
    segments.value = await getKnowledgeSegments(knowledgeId, documentId)
    if (!selectedId.value && segments.value[0]) select(segments.value[0])
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '分块结果加载失败'
  } finally {
    loading.value = false
  }
}

const select = (segment: KnowledgeSegment): void => {
  selectedId.value = segment.id
  editor.value = {
    content: segment.content,
    answer: segment.answer ?? '',
    keywords: segment.keywords.join(', '),
    headingPath: segment.heading_path.join(' / '),
    metadata: JSON.stringify(segment.metadata ?? {}, null, 2),
  }
  dirty.value = false
}

const parseMetadata = (): Record<string, unknown> => {
  try {
    const value = JSON.parse(editor.value.metadata || '{}')
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('元数据必须是 JSON 对象')
    return value as Record<string, unknown>
  } catch {
    throw new Error('元数据 JSON 格式不正确')
  }
}

const save = async (): Promise<void> => {
  const current = selected.value
  if (!current || !editor.value.content.trim()) return
  saving.value = true
  error.value = ''
  try {
    const updated = await updateKnowledgeSegment(knowledgeId, documentId, current.id, {
      content: editor.value.content.trim(),
      answer: editor.value.answer.trim() || null,
      keywords: editor.value.keywords
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean),
      metadata: parseMetadata(),
      heading_path: editor.value.headingPath
        .split('/')
        .map((item) => item.trim())
        .filter(Boolean),
    })
    const index = segments.value.findIndex((item) => item.id === updated.id)
    if (index >= 0) segments.value[index] = updated
    dirty.value = false
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '分块保存失败'
  } finally {
    saving.value = false
  }
}

const toggleEnabled = async (segment: KnowledgeSegment): Promise<void> => {
  try {
    const updated = await updateKnowledgeSegment(knowledgeId, documentId, segment.id, { enabled: !segment.enabled })
    const index = segments.value.findIndex((item) => item.id === updated.id)
    if (index >= 0) segments.value[index] = updated
    if (selectedId.value === updated.id) select(updated)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '分块状态更新失败'
  }
}

const addSegment = async (): Promise<void> => {
  const content = window.prompt('请输入新增分块内容')?.trim()
  if (!content) return
  try {
    const created = await createKnowledgeSegment(knowledgeId, documentId, { content })
    segments.value.push(created)
    select(created)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '新增分块失败'
  }
}

const splitSegment = async (): Promise<void> => {
  const current = selected.value
  if (!current) return
  const at = Number(window.prompt(`请输入拆分位置（1-${current.content.length - 1}）`, String(Math.floor(current.content.length / 2))))
  if (!Number.isInteger(at) || at <= 0 || at >= current.content.length) return
  try {
    const first = current.content.slice(0, at).trim()
    const second = current.content.slice(at).trim()
    const updated = await updateKnowledgeSegment(knowledgeId, documentId, current.id, { content: first })
    const created = await createKnowledgeSegment(knowledgeId, documentId, {
      content: second,
      parent_chunk_id: current.parent_chunk_id,
      metadata: current.metadata,
    })
    const index = segments.value.findIndex((item) => item.id === current.id)
    if (index >= 0) segments.value.splice(index, 1, updated, created)
    select(updated)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '分块拆分失败'
  }
}

const mergeWithPrevious = async (): Promise<void> => {
  const current = selected.value
  if (!current) return
  const index = segments.value.findIndex((item) => item.id === current.id)
  const previous = index > 0 ? segments.value[index - 1] : null
  if (!previous || previous.parent_chunk_id !== current.parent_chunk_id) {
    error.value = '只能合并同一父分块下的相邻分块'
    return
  }
  if (!window.confirm(`确定将分块 #${current.position} 合并到 #${previous.position} 吗？`)) return
  try {
    const updated = await updateKnowledgeSegment(knowledgeId, documentId, previous.id, {
      content: `${previous.content.trim()}\n\n${current.content.trim()}`,
    })
    await deleteKnowledgeSegment(knowledgeId, documentId, current.id)
    segments.value.splice(index - 1, 2, updated)
    select(updated)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '分块合并失败'
  }
}

const continueBuild = async (): Promise<void> => {
  if (!segments.value.length || enabledCount.value === 0) {
    error.value = '至少保留一个有效分块后才能继续'
    return
  }
  if (segments.value.some((item) => item.enabled && !item.content.trim())) {
    error.value = '存在空分块，请先修订或禁用'
    return
  }
  continuing.value = true
  error.value = ''
  try {
    const result = await confirmKnowledgeChunkReview(knowledgeId, documentId, { asyncIngest: true })
    const finished = result?.pipeline_run_id ? await waitForKnowledgePipelineRun(knowledgeId, result.pipeline_run_id) : null
    if (finished?.status === 'failed' || finished?.status === 'cancelled') {
      throw new Error(finished.error || result?.error || '索引构建失败')
    }
    await store.loadDetails(knowledgeId)
    await load()
    if (returnTo.value) {
      await router.push({
        path: returnTo.value,
        query: { datasetId: knowledgeId, documentId, reviewed: '1' },
      })
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '确认分块并继续失败'
  } finally {
    continuing.value = false
  }
}

const goBack = (): void => {
  if (dirty.value && !window.confirm('当前分块有未保存修改，确定离开吗？')) return
  if (returnTo.value) {
    router.push({ path: returnTo.value, query: { datasetId: knowledgeId, documentId } })
    return
  }
  router.push(`/knowledge/${knowledgeId}/documents/${documentId}`)
}

onMounted(() => void load())
</script>

<template>
  <AppLayout>
    <div class="chunk-review-page">
      <header class="review-header">
        <button class="back-button" type="button" @click="goBack"><ArrowLeftOutlined />返回文档</button>
        <div class="review-title">
          <span class="file-icon"><FileTextOutlined /></span>
          <div>
            <h1>{{ document?.name || '分块审阅' }}</h1>
            <p>分块结果审阅 · {{ segments.length }} 个分块 · {{ changedCount }} 个待索引</p>
          </div>
        </div>
        <div class="review-actions">
          <span class="review-status" :class="isReviewRequired ? 'waiting' : 'ready'">
            {{ isReviewRequired ? '待审阅' : '已确认' }}
          </span>
          <button class="secondary-button" type="button" :disabled="loading" @click="load"><ReloadOutlined />刷新</button>
          <button class="primary-button" type="button" :disabled="continuing" @click="continueBuild">
            <CheckCircleOutlined />{{ continuing ? '构建中…' : '确认分块并继续' }}
          </button>
        </div>
      </header>
      <p v-if="error" class="alert">{{ error }}</p>
      <main class="review-layout">
        <aside class="source-panel panel">
          <div class="panel-heading">
            <h2>原文定位</h2>
            <span>{{ document?.type || 'DOCUMENT' }}</span>
          </div>
          <div class="source-placeholder">
            <FileTextOutlined />
            <p>选择分块后显示来源页和标题路径</p>
            <small>{{ selected?.page_start ? `第 ${selected.page_start} 页` : '暂无页码信息' }}</small>
          </div>
          <div v-if="selected" class="source-meta">
            <strong>来源信息</strong>
            <span
              >页码：{{ selected.page_start || '—'
              }}{{ selected.page_end && selected.page_end !== selected.page_start ? `-${selected.page_end}` : '' }}</span
            >
            <span>标题路径：{{ selected.heading_path.join(' / ') || '—' }}</span>
            <span>父分块：{{ selected.parent_chunk_id || '无' }}</span>
          </div>
        </aside>
        <section class="list-panel panel">
          <div class="panel-heading">
            <div>
              <h2>分块结果</h2>
              <p>先审阅分块，再执行向量化和全文索引</p>
            </div>
            <button class="icon-button" type="button" title="新增分块" @click="addSegment"><PlusOutlined /></button>
          </div>
          <div class="toolbar">
            <label class="search-box"><FilterOutlined /><input v-model="query" type="search" placeholder="搜索分块内容" /></label>
            <select v-model="statusFilter">
              <option value="all">全部状态</option>
              <option value="enabled">已启用</option>
              <option value="disabled">已禁用</option>
              <option value="pending">待索引</option>
            </select>
          </div>
          <div v-if="loading" class="state">正在加载分块…</div>
          <div v-else-if="!filtered.length" class="state">暂无匹配分块</div>
          <VirtualList v-else :item-count="filtered.length" :item-height="166" max-height="calc(100vh - 260px)" class="chunk-list">
            <template #default="{ index }">
              <button
                class="chunk-item"
                :class="{ active: selectedId === filtered[index]?.id, disabled: !filtered[index]?.enabled }"
                type="button"
                @click="filtered[index] && select(filtered[index])"
              >
                <div class="chunk-item-head">
                  <span>#{{ filtered[index]?.position }}</span
                  ><span>{{ filtered[index]?.token_count }} Tokens</span
                  ><span>{{
                    filtered[index]?.enabled ? (filtered[index]?.embedding_status === 'ready' ? '已索引' : '待索引') : '已禁用'
                  }}</span>
                </div>
                <p>{{ filtered[index]?.content }}</p>
                <small
                  >{{ filtered[index]?.heading_path.join(' / ') || '无标题路径' }} ·
                  {{ filtered[index]?.page_start ? `P.${filtered[index]?.page_start}` : '无页码' }}</small
                >
              </button>
            </template>
          </VirtualList>
        </section>
        <aside class="editor-panel panel">
          <div class="panel-heading">
            <div>
              <h2>编辑分块</h2>
              <p>{{ selected ? `#${selected.position} · 修订内容会使索引待重建` : '请选择一个分块' }}</p>
            </div>
            <EditOutlined />
          </div>
          <template v-if="selected">
            <label>正文<textarea v-model="editor.content" rows="12" @input="dirty = true" /></label>
            <label>标题路径（用 / 分隔）<input v-model="editor.headingPath" @input="dirty = true" /></label>
            <label>问答答案<textarea v-model="editor.answer" rows="4" @input="dirty = true" /></label>
            <label>关键词（逗号分隔）<input v-model="editor.keywords" @input="dirty = true" /></label>
            <label>地矿元数据（JSON）<textarea v-model="editor.metadata" rows="5" @input="dirty = true" /></label>
            <div class="editor-actions">
              <button class="secondary-button" type="button" @click="splitSegment">拆分</button>
              <button class="secondary-button" type="button" @click="mergeWithPrevious">合并上一块</button>
              <button class="secondary-button" type="button" @click="toggleEnabled(selected)">
                <StopOutlined />{{ selected.enabled ? '禁用' : '恢复' }}
              </button>
              <button class="primary-button" type="button" :disabled="saving || !editor.content.trim()" @click="save">
                <SaveOutlined />{{ saving ? '保存中…' : '保存修订' }}
              </button>
            </div>
          </template>
          <div v-else class="state">选择中间列表中的分块开始编辑</div>
        </aside>
      </main>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.chunk-review-page {
  min-height: 100%;
  color: var(--q-kb-text);
  background: var(--q-kb-page);
}
.review-header {
  display: flex;
  align-items: center;
  gap: 18px;
  min-height: 78px;
  padding: 16px 28px;
  border-bottom: 1px solid var(--q-kb-border);
  background: var(--q-kb-surface);
}
.back-button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 0;
  color: var(--q-kb-text-secondary);
  background: transparent;
  cursor: pointer;
}
.review-title {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: 1;
  min-width: 0;
}
.review-title h1,
.panel-heading h2 {
  margin: 0;
  color: var(--q-kb-heading);
  font-size: 17px;
}
.review-title p,
.panel-heading p {
  margin: 4px 0 0;
  color: var(--q-kb-text-secondary);
  font-size: 12px;
}
.file-icon {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border-radius: 7px;
  color: var(--q-kb-primary);
  background: var(--q-kb-primary-soft);
}
.review-actions,
.editor-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.review-status {
  padding: 5px 9px;
  border-radius: 5px;
  font-size: 12px;
}
.review-status.waiting {
  color: var(--q-kb-warning);
  background: var(--q-kb-warning-bg);
}
.review-status.ready {
  color: var(--q-kb-success);
  background: var(--q-kb-success-bg);
}
.primary-button,
.secondary-button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
  padding: 0 11px;
  border-radius: 6px;
  font-size: 12px;
  cursor: pointer;
}
.primary-button {
  border: 1px solid var(--q-kb-primary);
  color: var(--q-kb-on-primary);
  background: var(--q-kb-primary);
}
.secondary-button {
  border: 1px solid var(--q-kb-border-strong);
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
}
.primary-button:disabled,
.secondary-button:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
.alert {
  margin: 16px 28px 0;
  padding: 10px 12px;
  border: 1px solid var(--q-kb-error);
  border-radius: 6px;
  color: var(--q-kb-error);
  background: var(--q-kb-error-bg);
  font-size: 12px;
}
.review-layout {
  display: grid;
  grid-template-columns: minmax(190px, 0.8fr) minmax(330px, 1.35fr) minmax(330px, 1fr);
  gap: 16px;
  padding: 22px 28px 36px;
}
.panel {
  min-height: calc(100vh - 145px);
  overflow: hidden;
  border: 1px solid var(--q-kb-border);
  border-radius: 9px;
  background: var(--q-kb-surface);
  box-shadow: 0 1px 2px var(--q-kb-shadow-color);
}
.panel-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  padding: 16px;
  border-bottom: 1px solid var(--q-kb-border);
}
.panel-heading > span {
  color: var(--q-kb-text-muted);
  font-size: 11px;
}
.source-placeholder {
  display: grid;
  min-height: 270px;
  place-items: center;
  align-content: center;
  gap: 8px;
  padding: 20px;
  color: var(--q-kb-text-muted);
  text-align: center;
}
.source-placeholder svg {
  font-size: 30px;
  color: var(--q-kb-primary);
}
.source-placeholder p {
  margin: 0;
  font-size: 12px;
}
.source-placeholder small {
  font-size: 11px;
}
.source-meta {
  display: grid;
  gap: 8px;
  margin: 0 16px 16px;
  padding: 12px;
  border-radius: 6px;
  background: var(--q-kb-page);
  color: var(--q-kb-text-secondary);
  font-size: 11px;
}
.source-meta strong {
  color: var(--q-kb-heading);
  font-size: 12px;
}
.toolbar {
  display: flex;
  gap: 8px;
  padding: 12px;
  border-bottom: 1px solid var(--q-kb-border);
}
.search-box {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 1;
  padding: 0 8px;
  border: 1px solid var(--q-kb-border);
  border-radius: 5px;
}
.search-box input {
  width: 100%;
  padding: 7px 0;
  border: 0;
  outline: 0;
  color: var(--q-kb-text);
  background: transparent;
  font-size: 12px;
}
.toolbar select {
  border: 1px solid var(--q-kb-border);
  border-radius: 5px;
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
  font-size: 12px;
}
.chunk-item {
  display: block;
  width: calc(100% - 20px);
  margin: 8px 10px;
  padding: 11px;
  border: 1px solid var(--q-kb-border);
  border-radius: 7px;
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
  text-align: left;
  cursor: pointer;
  box-sizing: border-box;
  height: 150px;
}
.chunk-item:hover,
.chunk-item.active {
  border-color: var(--q-kb-primary);
  background: var(--q-kb-primary-soft);
}
.chunk-item.disabled {
  opacity: 0.6;
}
.chunk-item-head {
  display: flex;
  gap: 9px;
  color: var(--q-kb-text-muted);
  font-size: 11px;
}
.chunk-item-head span:last-child {
  margin-left: auto;
  color: var(--q-kb-success);
}
.chunk-item.disabled .chunk-item-head span:last-child {
  color: var(--q-kb-error);
}
.chunk-item p {
  display: -webkit-box;
  margin: 7px 0;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 4;
  font-size: 12px;
  line-height: 1.55;
}
.chunk-item small {
  color: var(--q-kb-text-muted);
  font-size: 10px;
}
.editor-panel {
  padding-bottom: 16px;
}
.editor-panel > label {
  display: grid;
  gap: 6px;
  margin: 14px 16px 0;
  color: var(--q-kb-text-secondary);
  font-size: 11px;
}
.editor-panel input,
.editor-panel textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 8px;
  border: 1px solid var(--q-kb-border);
  border-radius: 5px;
  outline: 0;
  resize: vertical;
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
  font: inherit;
  font-size: 12px;
}
.editor-panel input:focus,
.editor-panel textarea:focus {
  border-color: var(--q-kb-focus);
  box-shadow: 0 0 0 3px var(--q-kb-primary-soft);
}
.editor-actions {
  justify-content: flex-end;
  margin: 16px;
}
.icon-button {
  border: 0;
  color: var(--q-kb-primary);
  background: transparent;
  cursor: pointer;
  font-size: 16px;
}
.state {
  padding: 38px 16px;
  color: var(--q-kb-text-muted);
  text-align: center;
  font-size: 12px;
}
@media (max-width: 1100px) {
  .review-layout {
    grid-template-columns: 220px minmax(300px, 1fr);
  }
  .editor-panel {
    grid-column: 1 / -1;
    min-height: auto;
  }
  .editor-panel > label {
    display: inline-grid;
    width: calc(50% - 28px);
    vertical-align: top;
  }
  .editor-actions {
    justify-content: flex-end;
  }
}
</style>
