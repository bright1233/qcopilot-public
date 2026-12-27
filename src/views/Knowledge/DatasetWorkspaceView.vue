<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeftOutlined,
  FileTextOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  SettingOutlined,
  SlidersOutlined,
} from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useKnowledgeStore } from '@/stores/knowledge'
import { useProjectStore } from '@/stores/project'
import {
  addKnowledgeMember,
  buildKnowledgeBase,
  getKnowledgeMembers,
  removeKnowledgeMember,
  uploadKnowledgeDocument,
  updateKnowledgeBase,
  waitForKnowledgePipelineRun,
} from '@/services/knowledge.service'
import type { KnowledgeBase } from '@/types'

const route = useRoute()
const router = useRouter()
const store = useKnowledgeStore()
const projectStore = useProjectStore()
const selectedId = computed(() => String(route.params.knowledgeId ?? ''))
const section = computed(() => String(route.params.section ?? 'documents'))
const selected = computed(() => store.bases.find((item) => item.id === selectedId.value) ?? store.bases[0])
const search = ref('')
const query = ref('胶东金矿的主要控矿因素是什么？')
const topK = ref(8)
const searchMethod = ref<'hybrid_search' | 'semantic_search' | 'full_text_search'>('hybrid_search')
const rerankingEnable = ref(true)
const scoreThresholdEnable = ref(false)
const scoreThreshold = ref(0.5)
const isLoading = ref(false)
const error = ref('')
const fileInput = ref<HTMLInputElement>()
const settingsForm = ref({
  name: '',
  description: '',
  permission: 'only_me',
  indexingTechnique: 'high_quality',
  docForm: 'text_model',
  summaryIndex: false,
})
const metadataFields = ref<Array<{ id: string; name: string; field_type: string; description: string; enabled: boolean }>>([])
const newMetadataName = ref('')
const members = ref<Awaited<ReturnType<typeof getKnowledgeMembers>>>([])
const newMemberUserId = ref('')
const newMemberRole = ref('viewer')

const tabs = [
  { id: 'documents', label: '文档', icon: FileTextOutlined },
  { id: 'hit-testing', label: '命中测试', icon: SearchOutlined },
  { id: 'pipeline', label: '知识构建 Pipeline', icon: SlidersOutlined },
  { id: 'runs', label: '运行记录', icon: ReloadOutlined },
  { id: 'settings', label: '设置', icon: SettingOutlined },
]

const documents = computed(() =>
  store.documents.filter((item) => !search.value || item.name.toLowerCase().includes(search.value.toLowerCase())),
)
const reviewDocuments = computed(() => store.documents.filter((item) => item.displayStatus === 'waiting_review'))
const pipeline = computed(() => store.pipeline)
const go = (next: string): void => void router.push(`/knowledge/${selectedId.value}/${next}`)
const openDocument = (documentId: string, displayStatus?: string): void => {
  const suffix = displayStatus === 'waiting_review' ? `/chunks/review` : ''
  void router.push(`/knowledge/${selectedId.value}/documents/${documentId}${suffix}`)
}

const load = async (): Promise<void> => {
  if (!projectStore.loaded) await projectStore.loadProjects()
  await store.load(projectStore.currentProject?.id)
  if (!selectedId.value && store.bases[0]) {
    go('documents')
    return
  }
  await store.loadDetails(selectedId.value)
  syncSettings(selected.value)
}

const syncSettings = (base: KnowledgeBase | undefined): void => {
  if (!base) return
  const retrieval = base.retrievalConfig ?? {}
  const index = base.indexingTechnique ?? 'high_quality'
  settingsForm.value = {
    name: base.name,
    description: base.description,
    permission: base.permission ?? 'only_me',
    indexingTechnique: index,
    docForm: base.docForm ?? 'text_model',
    summaryIndex: Boolean((base.summaryIndexSetting ?? {}).enabled),
  }
  topK.value = Number(retrieval.top_k ?? 8)
  searchMethod.value =
    retrieval.search_method === 'semantic_search' || retrieval.search_method === 'full_text_search'
      ? retrieval.search_method
      : 'hybrid_search'
  rerankingEnable.value = retrieval.reranking_enable !== false
  scoreThresholdEnable.value = retrieval.score_threshold_enabled === true
  scoreThreshold.value = Number(retrieval.score_threshold ?? 0.5)
}

const chooseUpload = (): void => fileInput.value?.click()
const upload = async (event: Event): Promise<void> => {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file || !selected.value) return
  isLoading.value = true
  error.value = ''
  try {
    const result = await uploadKnowledgeDocument(selected.value.id, file, { reviewBeforeIndex: true, asyncIngest: true })
    await store.load(projectStore.currentProject?.id)
    const finished = result?.pipeline_run_id ? await waitForKnowledgePipelineRun(selected.value.id, result.pipeline_run_id) : null
    await store.loadDetails(selected.value.id)
    if ((finished?.status === 'waiting_review' || result?.status === 'waiting_review') && result?.document_id) {
      await router.push(`/knowledge/${selected.value.id}/documents/${result.document_id}/chunks/review`)
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '文档上传失败'
  } finally {
    isLoading.value = false
    ;(event.target as HTMLInputElement).value = ''
  }
}

const build = async (): Promise<void> => {
  if (!selected.value) return
  isLoading.value = true
  error.value = ''
  try {
    const result = await buildKnowledgeBase(selected.value.id, { reviewBeforeIndex: true, asyncIngest: true })
    await store.load(projectStore.currentProject?.id)
    const queuedResult = result?.results?.find((item) => item.pipeline_run_id && item.document_id)
    const finished = queuedResult?.pipeline_run_id
      ? await waitForKnowledgePipelineRun(selected.value.id, queuedResult.pipeline_run_id)
      : null
    await store.loadDetails(selected.value.id)
    const reviewResult = result?.results?.find((item) => item.status === 'waiting_review' && item.document_id)
    const reviewDocumentId = finished?.status === 'waiting_review' ? finished.document_id : reviewResult?.document_id
    if (reviewDocumentId) {
      await router.push(`/knowledge/${selected.value.id}/documents/${reviewDocumentId}/chunks/review`)
    }
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '索引构建失败'
  } finally {
    isLoading.value = false
  }
}

const saveSettings = async (): Promise<void> => {
  if (!selected.value) return
  isLoading.value = true
  error.value = ''
  try {
    await updateKnowledgeBase(selected.value.id, {
      name: settingsForm.value.name,
      description: settingsForm.value.description,
      permission: settingsForm.value.permission,
      indexing_technique: settingsForm.value.indexingTechnique,
      doc_form: settingsForm.value.docForm,
      retrieval_config: {
        ...(selected.value.retrievalConfig ?? {}),
        top_k: topK.value,
        search_method: searchMethod.value,
        reranking_enable: rerankingEnable.value,
        score_threshold_enabled: scoreThresholdEnable.value,
        score_threshold: scoreThreshold.value,
      },
      summary_index_setting: { enabled: settingsForm.value.summaryIndex },
    })
    await store.load(projectStore.currentProject?.id)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '设置保存失败'
  } finally {
    isLoading.value = false
  }
}

const loadMetadata = async (): Promise<void> => {
  if (!selected.value) return
  try {
    const { getKnowledgeMetadataFields } = await import('@/services/knowledge.service')
    const [fields, loadedMembers] = await Promise.all([
      getKnowledgeMetadataFields(selected.value.id),
      getKnowledgeMembers(selected.value.id),
    ])
    metadataFields.value = fields
    members.value = loadedMembers
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '元数据加载失败'
  }
}

const addMetadata = async (): Promise<void> => {
  if (!selected.value || !newMetadataName.value.trim()) return
  try {
    const { createKnowledgeMetadataField } = await import('@/services/knowledge.service')
    const item = await createKnowledgeMetadataField(selected.value.id, { name: newMetadataName.value.trim(), field_type: 'string' })
    metadataFields.value.push(item)
    newMetadataName.value = ''
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '元数据字段创建失败'
  }
}

const addMember = async (): Promise<void> => {
  if (!selected.value || !newMemberUserId.value.trim()) return
  try {
    const member = await addKnowledgeMember(selected.value.id, {
      user_id: newMemberUserId.value.trim(),
      role: newMemberRole.value,
    })
    const index = members.value.findIndex((item) => item.user_id === member.user_id)
    if (index >= 0) members.value[index] = member
    else members.value.push(member)
    newMemberUserId.value = ''
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '成员保存失败'
  }
}

const removeMember = async (userId: string): Promise<void> => {
  if (!selected.value || !window.confirm(`确定移除成员 ${userId} 吗？`)) return
  try {
    await removeKnowledgeMember(selected.value.id, userId)
    members.value = members.value.filter((item) => item.user_id !== userId)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '成员移除失败'
  }
}

watch(selectedId, () => {
  void load()
})
watch(section, (value) => {
  if (value === 'settings') void loadMetadata()
})
onMounted(() => void load())
</script>

<template>
  <AppLayout>
    <div class="dify-workspace-page">
      <header class="dify-dataset-header">
        <button class="dify-back" type="button" @click="router.push('/knowledge')"><ArrowLeftOutlined />知识库</button>
        <div class="dify-dataset-title">
          <span class="dify-dataset-icon"><FileTextOutlined /></span>
          <div>
            <h1>{{ selected?.name || '知识库' }}</h1>
            <p>{{ selected?.description || '管理文档、分段和检索配置' }}</p>
          </div>
        </div>
        <div class="dify-header-actions">
          <span class="dify-status" :class="selected?.status === '已发布' ? 'ready' : 'running'"
            ><i />{{ selected?.status === '已发布' ? '可用' : selected?.status || '未配置' }}</span
          ><button class="dify-secondary-button" type="button" @click="build"><ReloadOutlined />重建索引</button>
        </div>
      </header>
      <nav class="dify-tabs">
        <button v-for="tab in tabs" :key="tab.id" type="button" :class="{ active: section === tab.id }" @click="go(tab.id)">
          <component :is="tab.icon" />{{ tab.label }}
        </button>
      </nav>
      <p v-if="error" class="dify-alert">{{ error }}</p>

      <section v-if="section === 'documents'" class="dify-content">
        <div class="dify-content-header">
          <div>
            <h2>文档</h2>
            <p>添加和管理知识库中的文档，查看解析与索引状态。</p>
          </div>
          <div class="dify-actions">
            <button class="dify-secondary-button" type="button" @click="chooseUpload"><PlusOutlined />添加文件</button
            ><input ref="fileInput" hidden type="file" @change="upload" />
          </div>
        </div>
        <div class="dify-toolbar">
          <label class="dify-search"><SearchOutlined /><input v-model="search" type="search" placeholder="搜索文档" /></label
          ><span class="dify-toolbar-count">{{ documents.length }} 个文档</span>
        </div>
        <div v-if="isLoading && !documents.length" class="dify-state">正在加载文档…</div>
        <div v-else-if="!documents.length" class="dify-empty-state">
          <FileTextOutlined />
          <h3>暂无文档</h3>
          <p>添加文件或文本后，文档会显示在这里。</p>
          <button class="dify-primary-button" type="button" @click="chooseUpload"><PlusOutlined />添加文件</button>
        </div>
        <div v-else class="dify-table-card">
          <table>
            <thead>
              <tr>
                <th>文档名称</th>
                <th>类型</th>
                <th>状态</th>
                <th>分段数</th>
                <th>命中次数</th>
                <th>更新时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="doc in documents" :key="doc.id">
                <td>
                  <button class="dify-document-link" type="button" @click="openDocument(doc.id, doc.displayStatus)">
                    <FileTextOutlined />{{ doc.name }}
                  </button>
                </td>
                <td>{{ doc.type }}</td>
                <td><StatusTag :value="doc.displayStatus || doc.status" /></td>
                <td>{{ doc.chunkCount || '—' }}</td>
                <td>{{ doc.hitCount || 0 }}</td>
                <td>{{ doc.uploadedAt }}</td>
                <td>
                  <button class="dify-link-button" type="button" @click="openDocument(doc.id, doc.displayStatus)">
                    {{ doc.displayStatus === 'waiting_review' ? '审阅分块' : '查看' }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section v-else-if="section === 'hit-testing'" class="dify-content">
        <div class="dify-content-header">
          <div>
            <h2>命中测试</h2>
            <p>输入问题，检查知识库的召回结果和证据质量。</p>
          </div>
        </div>
        <div class="dify-hit-layout">
          <div class="dify-form-card">
            <label>测试问题<textarea v-model="query" rows="7" placeholder="输入一个问题" /></label
            ><label
              >检索方式<select v-model="searchMethod">
                <option value="hybrid_search">混合检索</option>
                <option value="semantic_search">语义检索</option>
                <option value="full_text_search">全文检索</option>
              </select></label
            ><label>返回数量<input v-model.number="topK" type="number" min="1" max="50" /></label
            ><label class="dify-checkbox"><input v-model="rerankingEnable" type="checkbox" />启用重排</label
            ><label class="dify-checkbox"><input v-model="scoreThresholdEnable" type="checkbox" />启用分数阈值</label
            ><label v-if="scoreThresholdEnable"
              >最低分数<input v-model.number="scoreThreshold" type="number" min="0" max="1" step="0.05" /></label
            ><button
              class="dify-primary-button full"
              type="button"
              :disabled="store.retrievalLoading"
              @click="
                store.retrieve(query, selectedId, topK, {
                  search_method: searchMethod,
                  reranking_enable: rerankingEnable,
                  score_threshold_enabled: scoreThresholdEnable,
                  score_threshold: scoreThreshold,
                })
              "
            >
              {{ store.retrievalLoading ? '检索中…' : '开始测试' }}
            </button>
          </div>
          <div class="dify-results">
            <div class="dify-results-header">
              <h3>召回结果</h3>
              <span>{{ store.retrievalResults.length }} 条</span>
            </div>
            <div v-if="!store.retrievalResults.length" class="dify-state">执行测试后，结果将显示在这里。</div>
            <article v-for="(result, index) in store.retrievalResults" :key="result.id" class="dify-result-item">
              <div class="dify-rank">
                {{ index + 1 }}<small>{{ result.score.toFixed(2) }}</small>
              </div>
              <div>
                <strong>{{ result.title }}</strong
                ><small>{{ result.page }}</small>
                <p>{{ result.snippet }}</p>
                <div class="dify-result-metadata">
                  <span v-for="(value, key) in result.metadata" :key="key">{{ key }}：{{ value }}</span>
                </div>
              </div>
            </article>
          </div>
        </div>
      </section>

      <section v-else-if="section === 'pipeline'" class="dify-content">
        <div class="dify-content-header">
          <div>
            <h2>知识构建 Pipeline</h2>
            <p>查看运行状态；逐节点参数、连线和预览请进入 Pipeline 编辑器。</p>
          </div>
          <div class="dify-header-actions">
            <button class="dify-secondary-button" type="button" @click="router.push(`/knowledge/${selectedId}/pipeline`)">打开编辑器</button
            ><button class="dify-secondary-button" type="button" @click="go('runs')">运行记录</button
            ><button class="dify-primary-button" type="button" :disabled="isLoading" @click="build">
              <ReloadOutlined />{{ isLoading ? '构建中…' : '启动构建' }}
            </button>
          </div>
        </div>
        <div class="dify-pipeline-card">
          <div v-for="(item, index) in pipeline" :key="item.id" class="dify-pipeline-step">
            <span :class="item.status">{{ index + 1 }}</span>
            <div>
              <strong>{{ item.label }}</strong
              ><small>{{ item.description }}</small>
            </div>
            <em>{{ item.status === 'completed' ? '已完成' : item.status === 'running' ? '处理中' : '等待中' }}</em
            ><button
              v-if="item.id === 'chunk' && reviewDocuments.length"
              class="dify-pipeline-review-link"
              type="button"
              @click="openDocument(reviewDocuments[0].id, reviewDocuments[0].displayStatus)"
            >
              审阅分块（{{ reviewDocuments.length }}）</button
            ><b v-if="index < pipeline.length - 1">→</b>
          </div>
        </div>
      </section>

      <section v-else class="dify-content">
        <div class="dify-content-header">
          <div>
            <h2>设置</h2>
            <p>配置知识库基本信息、索引方式、分段结构、检索和访问权限。</p>
          </div>
          <button class="dify-primary-button" type="button" :disabled="isLoading" @click="saveSettings">保存设置</button>
        </div>
        <div class="dify-settings-grid">
          <div class="dify-form-card">
            <h3>基本信息</h3>
            <label>知识库名称<input v-model="settingsForm.name" /></label
            ><label>描述<textarea v-model="settingsForm.description" rows="4" /></label
            ><label
              >访问权限<select v-model="settingsForm.permission">
                <option value="only_me">仅自己</option>
                <option value="all_project_members">项目成员</option>
                <option value="partial_members">指定成员</option>
              </select></label
            >
          </div>
          <div class="dify-form-card">
            <h3>索引与检索</h3>
            <label
              >索引方式<select v-model="settingsForm.indexingTechnique">
                <option value="high_quality">高质量</option>
                <option value="economy">经济型</option>
              </select></label
            ><label
              >文档结构<select v-model="settingsForm.docForm">
                <option value="text_model">普通分段</option>
                <option value="hierarchical_model">Parent-Child</option>
                <option value="qa_model">问答模式</option>
              </select></label
            ><label>Top K<input v-model.number="topK" type="number" min="1" max="50" /></label
            ><label class="dify-checkbox"><input v-model="settingsForm.summaryIndex" type="checkbox" />启用 Summary Index</label>
          </div>
          <div class="dify-form-card">
            <div class="dify-form-card-title">
              <h3>元数据字段</h3>
              <span>{{ metadataFields.length }} 个字段</span>
            </div>
            <div class="dify-add-field">
              <input v-model="newMetadataName" placeholder="新字段名称" @keydown.enter="addMetadata" /><button
                class="dify-secondary-button"
                type="button"
                @click="addMetadata"
              >
                添加
              </button>
            </div>
            <div v-for="field in metadataFields" :key="field.id" class="dify-field-row">
              <span>{{ field.name }}</span
              ><small>{{ field.field_type }}</small>
            </div>
            <p v-if="!metadataFields.length" class="dify-help">暂未配置自定义元数据字段。</p>
          </div>
          <div class="dify-form-card">
            <div class="dify-form-card-title">
              <h3>指定成员</h3>
              <span>{{ members.length }} 位成员</span>
            </div>
            <div class="dify-add-field dify-member-add">
              <input v-model="newMemberUserId" placeholder="用户 ID" @keydown.enter="addMember" /><select v-model="newMemberRole">
                <option value="viewer">查看者</option>
                <option value="editor">编辑者</option>
                <option value="admin">管理员</option></select
              ><button class="dify-secondary-button" type="button" @click="addMember">添加</button>
            </div>
            <div v-for="member in members" :key="member.id" class="dify-field-row">
              <span>{{ member.user_id }}</span
              ><small
                >{{ member.role }}
                <button class="dify-inline-remove" type="button" @click="removeMember(member.user_id)">移除</button></small
              >
            </div>
            <p v-if="!members.length" class="dify-help">仅在“指定成员”权限下生效。</p>
          </div>
        </div>
      </section>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.dify-workspace-page {
  height: 100%;
  overflow: auto;
  color: var(--q-kb-text);
  background: var(--q-kb-page);
}
.dify-dataset-header {
  display: flex;
  align-items: center;
  gap: 20px;
  min-height: 82px;
  padding: 18px var(--q-kb-page-gutter);
  border-bottom: 1px solid var(--q-kb-border);
  background: var(--q-kb-surface);
}
.dify-back,
.dify-link-button {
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
.dify-dataset-title {
  display: flex;
  align-items: center;
  gap: 12px;
  flex: 1;
  min-width: 0;
}
.dify-dataset-icon {
  display: grid;
  width: 34px;
  height: 34px;
  flex: 0 0 34px;
  place-items: center;
  border-radius: 7px;
  color: var(--q-kb-primary);
  background: var(--q-kb-primary-soft);
}
h1 {
  overflow: hidden;
  margin: 0 0 4px;
  color: var(--q-kb-heading);
  font-size: 17px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dify-dataset-title p {
  margin: 0;
  overflow: hidden;
  color: var(--q-kb-text-secondary);
  font-size: var(--q-meta-size);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dify-header-actions,
.dify-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}
.dify-status {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--q-kb-text-secondary);
  font-size: var(--q-meta-size);
}
.dify-status i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--q-kb-text-muted);
}
.dify-status.ready i {
  background: var(--q-kb-success);
}
.dify-status.running i {
  background: var(--q-kb-warning);
}
.dify-tabs {
  display: flex;
  gap: 4px;
  position: sticky;
  z-index: 4;
  top: 0;
  padding: 0 var(--q-kb-page-gutter);
  border-bottom: 1px solid var(--q-kb-border);
  background: var(--q-kb-surface);
}
.dify-tabs button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 44px;
  padding: 0 14px;
  border: 0;
  border-bottom: 2px solid transparent;
  color: var(--q-kb-text-secondary);
  background: transparent;
  font-size: 12px;
  cursor: pointer;
}
.dify-tabs button:hover,
.dify-tabs button.active {
  border-bottom-color: var(--q-kb-primary);
  color: var(--q-kb-primary);
}
.dify-content {
  width: min(calc(100% - 48px), var(--q-kb-content-max));
  max-width: var(--q-kb-content-max);
  margin: 0 auto;
  padding: 32px 0 56px;
}
.dify-content-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 24px;
}
h2 {
  margin: 0 0 6px;
  color: var(--q-kb-heading);
  font-size: 20px;
  font-weight: 600;
}
.dify-content-header p {
  margin: 0;
  color: var(--q-kb-text-secondary);
  font-size: 13px;
}
.dify-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}
.dify-search {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 360px;
  height: 38px;
  padding: 0 10px;
  border: 1px solid var(--q-kb-border-strong);
  border-radius: 6px;
  color: var(--q-kb-text-muted);
  background: var(--q-kb-surface);
}
.dify-search input {
  flex: 1;
  min-width: 0;
  border: 0;
  outline: 0;
  color: var(--q-kb-text);
  background: transparent;
  font-size: 12px;
}
.dify-toolbar-count,
.dify-results-header span,
.dify-form-card-title span {
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
}
.dify-primary-button,
.dify-secondary-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 34px;
  padding: 0 13px;
  border-radius: 6px;
  font-size: 12px;
  cursor: pointer;
}
.dify-primary-button {
  border: 1px solid var(--q-kb-primary);
  color: var(--q-kb-on-primary);
  background: var(--q-kb-primary);
}
.dify-primary-button:hover {
  background: var(--q-kb-primary-hover);
}
.dify-primary-button:disabled {
  border-color: var(--q-kb-border-strong);
  color: var(--q-kb-text-muted);
  background: var(--q-kb-border);
  cursor: not-allowed;
}
.dify-primary-button.full {
  width: 100%;
  margin-top: 20px;
}
.dify-secondary-button {
  border: 1px solid var(--q-kb-border-strong);
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
}
.dify-secondary-button:hover {
  border-color: var(--q-kb-focus);
  color: var(--q-kb-primary);
}
.dify-table-card,
.dify-form-card,
.dify-results,
.dify-pipeline-card {
  border: 1px solid var(--q-kb-border);
  border-radius: 10px;
  background: var(--q-kb-surface);
  box-shadow: 0 1px 2px var(--q-kb-shadow-color);
}
.dify-table-card {
  overflow: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  min-width: 760px;
}
th,
td {
  padding: 14px 18px;
  border-bottom: 1px solid var(--q-kb-surface-subtle);
  color: var(--q-kb-text-secondary);
  font-size: 13px;
  text-align: left;
  white-space: nowrap;
}
th {
  color: var(--q-kb-text-muted);
  background: var(--q-kb-surface-soft);
  font-size: 12px;
  font-weight: 500;
}
th:nth-child(1),
td:nth-child(1) {
  width: 36%;
}
th:nth-child(2),
td:nth-child(2) {
  width: 8%;
}
th:nth-child(3),
td:nth-child(3) {
  width: 10%;
}
th:nth-child(4),
td:nth-child(4),
th:nth-child(5),
td:nth-child(5) {
  width: 9%;
}
th:nth-child(6),
td:nth-child(6) {
  width: 18%;
}
th:nth-child(7),
td:nth-child(7) {
  width: 10%;
}
tr:last-child td {
  border-bottom: 0;
}
tbody tr {
  transition: background-color 0.15s ease;
}
tbody tr:hover {
  background: var(--q-kb-primary-soft);
}
.dify-document-link {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  max-width: 250px;
  overflow: hidden;
  padding: 0;
  border: 0;
  color: var(--q-kb-text);
  background: transparent;
  font-size: 12px;
  cursor: pointer;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dify-document-link:hover,
.dify-link-button:hover {
  color: var(--q-kb-primary);
}
.dify-hit-layout {
  display: grid;
  grid-template-columns: 320px minmax(0, 1fr);
  gap: 16px;
}
.dify-form-card {
  padding: 20px;
}
.dify-form-card h3 {
  margin: 0 0 18px;
  color: var(--q-kb-text);
  font-size: 14px;
}
label {
  display: block;
  margin-top: 16px;
  color: var(--q-kb-text);
  font-size: var(--q-meta-size);
  font-weight: 500;
}
label:first-of-type {
  margin-top: 0;
}
textarea,
label > input,
label > select,
.dify-add-field input {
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
textarea:focus,
label > input:focus,
label > select:focus,
.dify-add-field input:focus {
  border-color: var(--q-kb-focus);
  box-shadow: 0 0 0 3px var(--q-kb-primary-soft);
}
.dify-results {
  overflow: hidden;
}
.dify-results-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 15px 18px;
  border-bottom: 1px solid var(--q-kb-border);
}
.dify-results-header h3 {
  margin: 0;
  color: var(--q-kb-text);
  font-size: 14px;
}
.dify-result-item {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr);
  gap: 12px;
  padding: 16px 18px;
  border-bottom: 1px solid var(--q-kb-surface-subtle);
}
.dify-result-item:last-child {
  border-bottom: 0;
}
.dify-result-item:hover {
  background: var(--q-kb-primary-soft);
}
.dify-rank {
  color: var(--q-kb-primary);
  font-size: 13px;
  font-weight: 600;
  text-align: center;
}
.dify-rank small,
.dify-result-item > div > small {
  display: block;
  margin-top: 4px;
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
  font-weight: 400;
}
.dify-result-item strong {
  color: var(--q-kb-text);
  font-size: 12px;
}
.dify-result-item p {
  margin: 8px 0;
  color: var(--q-kb-text-secondary);
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
}
.dify-result-metadata {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.dify-result-metadata span {
  padding: 2px 6px;
  border-radius: 3px;
  color: var(--q-kb-text);
  background: var(--q-kb-surface-subtle);
  font-size: var(--q-meta-size);
}
.dify-pipeline-card {
  display: flex;
  align-items: flex-start;
  overflow-x: auto;
  min-height: 178px;
  padding: 30px 22px;
}
.dify-pipeline-step {
  position: relative;
  display: flex;
  min-width: 126px;
  align-items: center;
  gap: 8px;
  flex-direction: column;
  text-align: center;
}
.dify-pipeline-step > span {
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border: 1px solid var(--q-kb-border-strong);
  border-radius: 50%;
  color: var(--q-kb-text-muted);
  background: var(--q-kb-surface);
  font-size: var(--q-meta-size);
}
.dify-pipeline-step > span.completed {
  border-color: var(--q-kb-success);
  color: var(--q-kb-on-primary);
  background: var(--q-kb-success);
}
.dify-pipeline-step > span.running {
  border-color: var(--q-kb-warning);
  color: var(--q-kb-on-primary);
  background: var(--q-kb-warning);
}
.dify-pipeline-step div {
  display: flex;
  gap: 4px;
  flex-direction: column;
}
.dify-pipeline-step strong {
  color: var(--q-kb-text);
  font-size: var(--q-meta-size);
}
.dify-pipeline-step small,
.dify-pipeline-step em {
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
  font-style: normal;
}
.dify-pipeline-step b {
  position: absolute;
  top: 8px;
  right: -12px;
  color: var(--q-kb-border-strong);
  font-weight: 400;
}
.dify-pipeline-review-link {
  margin-top: 2px;
  padding: 0;
  border: 0;
  color: var(--q-kb-primary);
  background: transparent;
  font-size: 11px;
  cursor: pointer;
}
.dify-settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.dify-settings-grid .dify-form-card:last-child {
  grid-column: 1 / -1;
}
.dify-form-card-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.dify-form-card-title h3 {
  margin-bottom: 18px;
}
.dify-add-field {
  display: flex;
  gap: 8px;
}
.dify-add-field input {
  margin: 0;
}
.dify-member-add select {
  min-width: 88px;
  padding: 0 7px;
  border: 1px solid var(--q-kb-border-strong);
  border-radius: 5px;
  color: var(--q-kb-text);
  background: var(--q-kb-surface);
  font-size: var(--q-meta-size);
}
.dify-field-row {
  display: flex;
  justify-content: space-between;
  margin-top: 10px;
  padding: 9px 10px;
  border-radius: 5px;
  color: var(--q-kb-text);
  background: var(--q-kb-surface-soft);
  font-size: 12px;
}
.dify-field-row small {
  color: var(--q-kb-text-muted);
}
.dify-inline-remove {
  margin-left: 6px;
  padding: 0;
  border: 0;
  color: var(--q-kb-error);
  background: transparent;
  font-size: var(--q-meta-size);
  cursor: pointer;
}
.dify-checkbox {
  display: flex;
  align-items: center;
  gap: 7px;
}
.dify-checkbox input {
  width: auto;
  margin: 0;
}
.dify-help {
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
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
.dify-empty-state,
.dify-state {
  padding: 56px 20px;
  color: var(--q-kb-text-muted);
  text-align: center;
}
.dify-empty-state .anticon {
  color: var(--q-kb-text-muted);
  font-size: 26px;
}
.dify-empty-state h3 {
  margin: 10px 0 5px;
  color: var(--q-kb-text);
  font-size: 14px;
}
.dify-empty-state p {
  margin: 0 0 16px;
  font-size: 12px;
}
@media (max-width: 800px) {
  .dify-dataset-header {
    align-items: flex-start;
    padding: 16px;
    gap: 12px;
    flex-wrap: wrap;
  }
  .dify-header-actions {
    width: 100%;
    justify-content: flex-end;
  }
  .dify-tabs {
    overflow-x: auto;
    padding: 0 16px;
  }
  .dify-content {
    width: calc(100% - 32px);
    padding: 22px 0 40px;
  }
  .dify-hit-layout,
  .dify-settings-grid {
    grid-template-columns: 1fr;
  }
  .dify-settings-grid .dify-form-card:last-child {
    grid-column: auto;
  }
  .dify-alert {
    width: calc(100% - 32px);
    margin: 12px auto 0;
  }
}
@media (min-width: 801px) and (max-width: 1100px) {
  .dify-content {
    padding-left: 0;
    padding-right: 0;
  }
}
</style>
