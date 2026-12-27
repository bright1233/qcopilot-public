<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  BookOutlined,
  FileTextOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  SettingOutlined,
  SlidersOutlined,
  UploadOutlined,
} from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import MetricCard from '@/components/common/MetricCard.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useKnowledgeStore } from '@/stores/knowledge'
import { buildKnowledgeBase, uploadKnowledgeDocument } from '@/services/knowledge.service'
import { useProjectStore } from '@/stores/project'

const store = useKnowledgeStore()
const projectStore = useProjectStore()
const route = useRoute()
const router = useRouter()
const navSlugs: Record<string, string> = {
  我的知识库: 'library',
  文档管理: 'documents',
  '知识构建 Pipeline': 'pipeline',
  'Chunk 管理': 'chunks',
  元数据管理: 'metadata',
  检索测试: 'retrieval',
  设置: 'settings',
}
const navBySlug = Object.fromEntries(Object.entries(navSlugs).map(([label, slug]) => [slug, label])) as Record<string, string>
const activeNav = ref(navBySlug[String(route.params.section)] ?? '我的知识库')
const search = ref('')
const retrievalQuery = ref('胶东金矿的主要控矿因素是什么？')
const selectedId = ref(typeof route.params.knowledgeId === 'string' ? route.params.knowledgeId : '')
const isBuilding = ref(false)
const selected = computed(() => store.bases.find((item) => item.id === selectedId.value) ?? store.bases[0])
const filteredDocuments = computed(() => store.documents.filter((item) => item.name.includes(search.value)))
const pipelineSteps = computed(() => store.pipeline)
const metadataFields = ['矿种', '矿床', '区域', '地层', '构造', '年代', '报告类型', '年份', '项目']
const chunkRows = computed(() => store.chunks.filter((chunk) => chunk.document.includes(search.value)).slice(0, 20))
const metadataSaved = ref(false)
const baseModalOpen = ref(false)
const editingBaseId = ref<string | null>(null)
const baseForm = ref({ name: '', description: '', embeddingModel: 'text-embedding-v4' })
const uploadInput = ref<HTMLInputElement>()
const retrievalTopK = ref(8)
const chunkStrategy = ref('')
const chunkSize = ref<number | undefined>(undefined)
const chunkOverlap = ref<number | undefined>(undefined)
const preservePage = ref(false)
const preserveTitle = ref(false)
const metadataEnabled = ref<Record<string, boolean>>(Object.fromEntries(metadataFields.map((field) => [field, true])))
const metadataTypes = ref<Record<string, string>>(Object.fromEntries(metadataFields.map((field) => [field, '文本'])))
const isSaving = ref(false)
const mutationError = ref('')
const chunkAverageTokens = computed(() =>
  store.chunks.length ? Math.round(store.chunks.reduce((sum, chunk) => sum + chunk.tokens, 0) / store.chunks.length) : null,
)
const vectorReadyCount = computed(() => store.chunks.filter((chunk) => chunk.status === '已向量化').length)
const vectorReadyPercent = computed(() =>
  store.chunks.length ? `${((vectorReadyCount.value / store.chunks.length) * 100).toFixed(1)}%` : '—',
)
const pendingVectorCount = computed(() => Math.max(0, store.chunks.length - vectorReadyCount.value))

onMounted(async () => {
  if (!projectStore.loaded) await projectStore.loadProjects()
  await store.load(projectStore.currentProject?.id)
  if (!store.bases.some((base) => base.id === selectedId.value)) selectedId.value = store.bases[0]?.id ?? ''
})
watch([selectedId, activeNav], ([id, nav]) => {
  if (!id || !navSlugs[nav]) return
  const target = `/knowledge/${id}/${navSlugs[nav]}`
  if (route.path !== target) void router.replace(target)
})
watch(
  () => [route.params.knowledgeId, route.params.section],
  ([id, section]) => {
    if (typeof id === 'string' && id !== selectedId.value) selectedId.value = id
    const nextNav = navBySlug[String(section ?? '')]
    if (nextNav && nextNav !== activeNav.value) activeNav.value = nextNav
  },
)
watch(
  () => projectStore.currentProject?.id,
  async (projectId, previousProjectId) => {
    if (!projectId || projectId === previousProjectId) return
    await store.load(projectId)
    selectedId.value = store.bases[0]?.id ?? ''
  },
)
const syncConfigFromBase = (base: typeof selected.value): void => {
  const chunkConfig = base?.chunkConfig ?? {}
  chunkStrategy.value = String(chunkConfig.strategy ?? '服务端未配置')
  chunkSize.value = typeof chunkConfig.size === 'number' ? chunkConfig.size : undefined
  chunkOverlap.value = typeof chunkConfig.overlap === 'number' ? chunkConfig.overlap : undefined
  preservePage.value = chunkConfig.preserve_page === true
  preserveTitle.value = chunkConfig.preserve_title === true
}
watch(selectedId, (id) => {
  if (store.loaded) void store.loadDetails(id)
  syncConfigFromBase(selected.value)
})
watch(selected, (base) => syncConfigFromBase(base), { immediate: true })

const runPipeline = async (): Promise<void> => {
  isBuilding.value = true
  try {
    if (selected.value) await buildKnowledgeBase(selected.value.id)
    await store.load(projectStore.currentProject?.id)
    await store.loadDetails(selected.value?.id)
  } finally {
    isBuilding.value = false
  }
}

const runRetrieval = (): void => {
  void store.retrieve(retrievalQuery.value, selected.value?.id, retrievalTopK.value)
}
const saveChunkConfig = async (): Promise<void> => {
  if (!selected.value) return
  isSaving.value = true
  mutationError.value = ''
  try {
    await store.updateBase(selected.value.id, {
      chunk_config: {
        strategy: chunkStrategy.value,
        size: chunkSize.value,
        overlap: chunkOverlap.value,
        preserve_page: preservePage.value,
        preserve_title: preserveTitle.value,
      },
    })
  } catch (error) {
    mutationError.value = error instanceof Error ? error.message : '分块配置保存失败'
  } finally {
    isSaving.value = false
  }
}
const saveMetadataConfig = async (): Promise<void> => {
  if (!selected.value) return
  isSaving.value = true
  mutationError.value = ''
  try {
    await store.updateBase(selected.value.id, {
      pipeline_config: {
        metadata_fields: metadataFields
          .filter((field) => metadataEnabled.value[field])
          .map((field) => ({ name: field, type: metadataTypes.value[field] })),
      },
    })
    metadataSaved.value = true
  } catch (error) {
    mutationError.value = error instanceof Error ? error.message : '元数据配置保存失败'
  } finally {
    isSaving.value = false
  }
}
const saveKnowledgeSettings = async (): Promise<void> => {
  if (!selected.value) return
  isSaving.value = true
  mutationError.value = ''
  try {
    await store.updateBase(selected.value.id, { retrieval_config: { top_k: retrievalTopK.value } })
  } catch (error) {
    mutationError.value = error instanceof Error ? error.message : '检索配置保存失败'
  } finally {
    isSaving.value = false
  }
}
const exportChunks = (): void => {
  const blob = new Blob([JSON.stringify(store.chunks, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${selected.value?.id ?? 'knowledge'}-chunks.json`
  anchor.click()
  URL.revokeObjectURL(url)
}
const chooseUpload = (): void => {
  uploadInput.value?.click()
}
const uploadFile = async (event: Event): Promise<void> => {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file || !selected.value) return
  await uploadKnowledgeDocument(selected.value.id, file)
  await store.load(projectStore.currentProject?.id)
  await store.loadDetails(selected.value.id)
}
const openBaseModal = (base = selected.value): void => {
  editingBaseId.value = base?.id ?? null
  baseForm.value = base
    ? { name: base.name, description: base.description, embeddingModel: base.embeddingModel }
    : { name: '', description: '', embeddingModel: 'text-embedding-v4' }
  baseModalOpen.value = true
}
const saveBase = async (): Promise<void> => {
  if (!baseForm.value.name.trim()) {
    mutationError.value = '请输入知识库名称'
    return
  }
  if (!projectStore.currentProject?.id && !editingBaseId.value) {
    mutationError.value = '请先选择当前项目'
    return
  }
  isSaving.value = true
  mutationError.value = ''
  try {
    if (editingBaseId.value)
      await store.updateBase(editingBaseId.value, { name: baseForm.value.name, description: baseForm.value.description })
    else await store.createBase(baseForm.value.name, baseForm.value.description, projectStore.currentProject!.id)
    baseModalOpen.value = false
  } catch (error) {
    mutationError.value = error instanceof Error ? error.message : '知识库保存失败'
  } finally {
    isSaving.value = false
  }
}
const copyBase = async (base: (typeof store.bases)[number]): Promise<void> => {
  if (!projectStore.currentProject?.id) {
    mutationError.value = '请先选择当前项目'
    return
  }
  isSaving.value = true
  mutationError.value = ''
  try {
    await store.createBase(`${base.name}（副本）`, base.description, projectStore.currentProject.id)
  } catch (error) {
    mutationError.value = error instanceof Error ? error.message : '知识库复制失败'
  } finally {
    isSaving.value = false
  }
}
const deleteBase = async (base: (typeof store.bases)[number]): Promise<void> => {
  if (store.bases.length <= 1) return
  isSaving.value = true
  mutationError.value = ''
  try {
    await store.disableBase(base.id)
    if (selectedId.value === base.id) {
      const next = store.bases.find((item) => item.id !== base.id)
      selectedId.value = next?.id ?? ''
    }
  } catch (error) {
    mutationError.value = error instanceof Error ? error.message : '知识库停用失败'
  } finally {
    isSaving.value = false
  }
}
</script>

<template>
  <AppLayout>
    <div class="knowledge-page">
      <aside class="knowledge-sidebar panel">
        <h2>知识库管理</h2>
        <button
          v-for="nav in [
            { label: '我的知识库', icon: BookOutlined },
            { label: '文档管理', icon: FileTextOutlined },
            { label: '知识构建 Pipeline', icon: SlidersOutlined },
            { label: 'Chunk 管理', icon: SlidersOutlined },
            { label: '元数据管理', icon: SettingOutlined },
            { label: '检索测试', icon: SearchOutlined },
            { label: '设置', icon: SettingOutlined },
          ]"
          :key="nav.label"
          type="button"
          :class="{ active: activeNav === nav.label }"
          @click="activeNav = nav.label"
        >
          <component :is="nav.icon" />{{ nav.label }}
        </button>
        <div class="sidebar-collapse">收起　«</div>
      </aside>

      <section class="knowledge-content">
        <p v-if="mutationError" class="mutation-error">{{ mutationError }}</p>
        <template v-if="activeNav === '知识构建 Pipeline'">
          <PageHeader
            eyebrow="KNOWLEDGE PIPELINE / 03"
            title="知识构建 Pipeline"
            description="可视化查看文档解析、清洗、结构识别、分块、元数据提取、向量化与索引状态。"
            ><a-button :loading="isBuilding" type="primary" @click="runPipeline"
              ><ReloadOutlined />{{ isBuilding ? '构建中...' : '启动构建' }}</a-button
            ></PageHeader
          >
          <div class="pipeline-detail panel">
            <div class="pipeline-detail-head">
              <div>
                <strong>{{ selected?.name }}</strong>
                <p>构建方式：增量构建　·　最近更新：{{ selected?.updatedAt }}</p>
              </div>
              <StatusTag :value="isBuilding ? '构建中' : (selected?.status ?? '待配置')" />
            </div>
            <div class="pipeline-flow">
              <div v-for="(step, index) in pipelineSteps" :key="step.id" class="pipeline-node-wrap">
                <div class="pipeline-node" :class="step.status">
                  <span>{{ index + 1 }}</span
                  ><strong>{{ step.label }}</strong
                  ><small>{{ step.description }}</small
                  ><em v-if="step.status === 'completed'">成功 {{ step.success }}　失败 {{ step.failure }}</em
                  ><em v-else-if="step.status === 'running'">处理中 {{ step.count }}</em
                  ><em v-else>等待执行</em>
                </div>
                <b v-if="index < pipelineSteps.length - 1">→</b>
              </div>
            </div>
          </div>
          <div class="pipeline-config-grid">
            <div class="config-card panel">
              <h3>Chunk 参数</h3>
              <label
                >分块方式<a-select
                  v-model:value="chunkStrategy"
                  :options="
                    ['服务端未配置', '按标题 / 固定长度', 'Parent-Child', '固定长度'].map((value) => ({ label: value, value }))
                  " /></label
              ><label>Chunk Size<a-input v-model:value="chunkSize" suffix="tokens" /></label
              ><label>Overlap<a-input v-model:value="chunkOverlap" suffix="tokens" /></label
              ><a-checkbox v-model:checked="preservePage">保留页码</a-checkbox
              ><a-checkbox v-model:checked="preserveTitle">保留标题</a-checkbox
              ><a-button block :loading="isSaving" @click="saveChunkConfig">保存分块配置</a-button>
            </div>
            <div class="config-card panel">
              <h3>地矿元数据字段</h3>
              <div class="metadata-tags">
                <span v-for="tag in metadataFields.filter((field) => metadataEnabled[field])" :key="tag">{{ tag }} ✓</span>
              </div>
              <p>当前配置来自知识库服务端；字段变更将写入 Pipeline 配置。</p>
              <a-button @click="activeNav = '元数据管理'">编辑字段配置</a-button>
            </div>
            <div class="config-card panel">
              <h3>索引与检索</h3>
              <div class="config-line">
                <span>向量模型</span><b>{{ selected?.embeddingModel ?? '—' }}</b>
              </div>
              <div class="config-line"><span>相似度阈值</span><b>服务端默认</b></div>
              <div class="config-line">
                <span>Top K</span><b>{{ retrievalTopK }}</b>
              </div>
              <a-button block @click="activeNav = '检索测试'">查看检索配置</a-button>
            </div>
          </div>
        </template>

        <template v-else-if="activeNav === '检索测试'">
          <PageHeader
            eyebrow="RETRIEVAL TEST / 03"
            title="检索测试"
            description="检查真实知识库的向量召回、关键词召回、融合、重排与可追溯证据。"
            ><a-button type="primary" @click="runRetrieval">执行检索</a-button></PageHeader
          >
          <div class="retrieval-layout">
            <div class="retrieval-input panel">
              <h3>测试问题</h3>
              <a-textarea v-model:value="retrievalQuery" :rows="5" placeholder="输入检索问题..." @keydown.enter.prevent="runRetrieval" />
              <div class="retrieval-options">
                <a-select v-model:value="selectedId" :options="store.bases.map((base) => ({ label: base.name, value: base.id }))" /><a-input
                  v-model:value="retrievalTopK"
                  addon-before="Top K"
                /><span class="server-default">相似度阈值：服务端默认策略</span>
              </div>
              <a-button :loading="store.retrievalLoading" type="primary" block @click="runRetrieval">{{
                store.retrievalLoading ? '检索中...' : '开始检索'
              }}</a-button>
            </div>
            <div class="retrieval-results panel">
              <div class="results-head">
                <h3>召回结果</h3>
                <span>{{ store.retrievalResults.length }} 条结果</span>
              </div>
              <div v-if="store.retrievalResults.length === 0" class="retrieval-empty">输入问题并执行真实检索，结果将显示在这里。</div>
              <div v-for="result in store.retrievalResults" :key="result.id" class="retrieval-result">
                <div class="result-score">{{ result.score.toFixed(2) }}<small>相似度</small></div>
                <div class="result-main">
                  <strong>{{ result.title }}</strong
                  ><small
                    >{{ result.page }}　·　{{
                      Object.entries(result.metadata)
                        .map(([key, value]) => `${key}：${value}`)
                        .join('　')
                    }}</small
                  >
                  <p>{{ result.snippet }}</p>
                  <a-button size="small" @click="activeNav = '文档管理'"><FileTextOutlined />查看原文</a-button>
                </div>
              </div>
            </div>
          </div>
        </template>

        <template v-else-if="activeNav === 'Chunk 管理'">
          <PageHeader
            eyebrow="KNOWLEDGE CHUNKS / 03"
            title="Chunk 管理"
            description="查看文档分块结果、Token 数量和向量化状态，支持按文档检索分块。"
            ><a-button type="primary" @click="activeNav = '知识构建 Pipeline'"><SlidersOutlined />调整分块策略</a-button></PageHeader
          >
          <div class="chunk-summary">
            <MetricCard
              label="分块总数"
              :value="selected?.chunks?.toLocaleString() ?? '0'"
              hint="按当前 Pipeline 统计"
              icon="▦"
              color="var(--q-chart-blue)"
            /><MetricCard
              label="平均 Token"
              :value="chunkAverageTokens ?? '—'"
              hint="来自当前服务端 Chunk 列表"
              icon="↔"
              color="var(--q-chart-teal)"
            /><MetricCard
              label="向量化完成"
              :value="vectorReadyPercent"
              :hint="store.chunks.length ? `${pendingVectorCount} 个待处理` : '服务端未返回 Chunk'"
              icon="⬡"
              color="var(--q-chart-purple)"
            />
          </div>
          <div class="documents-panel panel">
            <div class="panel-title">
              <strong>分块列表</strong>
              <div>
                <a-input v-model:value="search" placeholder="搜索来源文档" size="small"
                  ><template #prefix><SearchOutlined /></template></a-input
                ><a-button size="small" @click="exportChunks">导出 Chunk JSON</a-button>
              </div>
            </div>
            <table>
              <thead>
                <tr>
                  <th>Chunk ID</th>
                  <th>来源文档</th>
                  <th>内容摘要</th>
                  <th>Tokens</th>
                  <th>向量状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="chunk in chunkRows" :key="chunk.id">
                  <td>
                    <code>{{ chunk.id }}</code>
                  </td>
                  <td>{{ chunk.document }}</td>
                  <td>{{ chunk.text }}</td>
                  <td>{{ chunk.tokens }}</td>
                  <td><StatusTag :value="chunk.status" /></td>
                  <td><a-button size="small" @click="search = chunk.document">筛选来源</a-button></td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>

        <template v-else-if="activeNav === '元数据管理'">
          <PageHeader
            eyebrow="KNOWLEDGE METADATA / 03"
            title="元数据管理"
            description="维护地矿领域检索字段，字段会同步到 Chunk、引用和报告生成流程。"
            ><a-button type="primary" :loading="isSaving" @click="saveMetadataConfig"
              ><SettingOutlined />{{ metadataSaved ? '已保存' : '保存配置' }}</a-button
            ></PageHeader
          >
          <div class="metadata-layout">
            <div class="config-card panel">
              <h3>字段配置</h3>
              <p>启用的字段将参与检索过滤与结果排序。</p>
              <div class="metadata-field-row" v-for="field in metadataFields" :key="field">
                <a-checkbox v-model:checked="metadataEnabled[field]">{{ field }}</a-checkbox
                ><a-select
                  v-model:value="metadataTypes[field]"
                  :options="['文本', '枚举', '数值', '日期'].map((value) => ({ label: value, value }))"
                />
              </div>
              <a-button block :loading="isSaving" @click="saveMetadataConfig">{{ metadataSaved ? '已保存' : '应用字段配置' }}</a-button>
            </div>
            <div class="documents-panel panel">
              <div class="panel-title">
                <strong>字段覆盖率</strong><span class="text-muted">{{ selected?.documents ?? 0 }} 份文档</span>
              </div>
              <div class="retrieval-empty">服务端当前未提供字段级提取覆盖率统计。</div>
            </div>
          </div>
        </template>

        <template v-else-if="activeNav === '设置'">
          <PageHeader eyebrow="KNOWLEDGE SETTINGS / 03" title="知识库设置" description="配置知识库名称、默认检索参数、引用策略与访问范围。"
            ><a-button type="primary" :loading="isSaving" @click="saveKnowledgeSettings">保存设置</a-button></PageHeader
          >
          <div class="settings-grid">
            <div class="config-card panel">
              <h3>基础信息</h3>
              <div class="settings-readonly">
                <span>知识库名称</span><strong>{{ selected?.name ?? '—' }}</strong>
              </div>
              <div class="settings-readonly">
                <span>描述</span><strong>{{ selected?.description ?? '—' }}</strong>
              </div>
              <div class="settings-readonly"><span>访问范围</span><strong>服务端项目范围</strong></div>
            </div>
            <div class="config-card panel">
              <h3>检索默认值</h3>
              <label>Top K<a-input v-model:value="retrievalTopK" /></label>
              <div class="settings-readonly"><span>相似度阈值</span><strong>服务端默认</strong></div>
              <div class="settings-readonly"><span>引用展示</span><strong>服务端返回 Citation</strong></div>
              <div class="settings-readonly">
                <span>Pipeline 配置</span><strong>{{ Object.keys(selected?.pipelineConfig ?? {}).length ? '已配置' : '未配置' }}</strong>
              </div>
              <div class="settings-readonly">
                <span>当前证据</span><strong>{{ store.retrievalResults.length ? '已返回真实召回证据' : '尚未执行检索' }}</strong>
              </div>
            </div>
          </div>
        </template>

        <template v-else-if="activeNav === '文档管理'">
          <PageHeader
            eyebrow="KNOWLEDGE DOCUMENTS / 03"
            title="知识库文档"
            description="按知识库查看、上传和检索原始文档，并进入对应的 Chunk 结果。"
          >
            <a-button @click="chooseUpload"><UploadOutlined />上传文档</a-button>
            <input
              ref="uploadInput"
              type="file"
              accept=".pdf,.docx,.pptx,.md,.markdown,.html,.json"
              style="display: none"
              @change="uploadFile"
            />
            <a-button :loading="isBuilding" type="primary" @click="runPipeline"
              ><ReloadOutlined />{{ isBuilding ? '构建中...' : '重建索引' }}</a-button
            >
          </PageHeader>
          <div class="documents-panel panel">
            <div class="panel-title document-toolbar">
              <div>
                <strong>文档列表</strong>
                <span class="text-muted">{{ selected?.name ?? '请先选择知识库' }}</span>
              </div>
              <div>
                <a-select
                  v-model:value="selectedId"
                  class="document-base-select"
                  placeholder="选择知识库"
                  :options="store.bases.map((base) => ({ label: base.name, value: base.id }))"
                />
                <a-input v-model:value="search" placeholder="搜索文件名" size="small">
                  <template #prefix><SearchOutlined /></template>
                </a-input>
              </div>
            </div>
            <table v-if="filteredDocuments.length">
              <thead>
                <tr>
                  <th>文件名</th>
                  <th>文件类型</th>
                  <th>状态</th>
                  <th>页数</th>
                  <th>上传时间</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="document in filteredDocuments" :key="document.id">
                  <td><FileTextOutlined /> {{ document.name }}</td>
                  <td>{{ document.type }}</td>
                  <td><StatusTag :value="document.status" /></td>
                  <td>{{ document.pages }}</td>
                  <td>{{ document.uploadedAt }}</td>
                  <td><a-button size="small" @click="activeNav = 'Chunk 管理'">查看 Chunk</a-button></td>
                </tr>
              </tbody>
            </table>
            <div v-else class="retrieval-empty">
              {{ selected ? (search ? '没有找到匹配的文档。' : '当前知识库暂无文档，请先上传。') : '暂无可访问的知识库。' }}
            </div>
          </div>
        </template>

        <template v-else>
          <PageHeader
            eyebrow="KNOWLEDGE HUB / 03"
            :title="selected?.name ?? '我的知识库'"
            :description="selected?.description ?? '管理地矿领域知识与检索资源。'"
            ><a-button type="primary" @click="openBaseModal(undefined)"><PlusOutlined />新建知识库</a-button
            ><a-button @click="chooseUpload"><UploadOutlined />上传文档</a-button
            ><input
              ref="uploadInput"
              type="file"
              accept=".pdf,.docx,.pptx,.md,.markdown,.html,.json"
              style="display: none"
              @change="uploadFile"
            /><a-button @click="runPipeline"><ReloadOutlined />重建索引</a-button></PageHeader
          >
          <div class="base-grid">
            <article
              v-for="base in store.bases"
              :key="base.id"
              class="base-card panel"
              :class="{ selected: base.id === selectedId }"
              tabindex="0"
              @click="selectedId = base.id"
              @keydown.enter="selectedId = base.id"
            >
              <div class="base-card-head"><BookOutlined /><StatusTag :value="base.status" /></div>
              <h3>{{ base.name }}</h3>
              <p>{{ base.description }}</p>
              <footer>
                <span>{{ base.documents }} 文档</span><span>{{ base.chunks.toLocaleString() }} Chunk</span
                ><button type="button" title="复制知识库" @click.stop="copyBase(base)">复制</button
                ><button type="button" title="删除知识库" @click.stop="deleteBase(base)">删除</button>
              </footer>
            </article>
          </div>
          <div class="knowledge-meta">
            <span>知识库 ID：{{ selected?.id ?? '—' }}</span
            ><span>Embedding：{{ selected?.embeddingModel ?? '—' }}</span
            ><StatusTag :value="selected?.status ?? '待配置'" />
          </div>
          <div class="metric-grid">
            <MetricCard
              label="文档数"
              :value="selected?.documents ?? 0"
              hint="服务端实时统计"
              icon="▤"
              color="var(--q-chart-blue)"
            /><MetricCard
              label="分块数"
              :value="vectorReadyCount.toLocaleString()"
              hint="服务端实时统计"
              icon="▦"
              color="var(--q-primary)"
            /><MetricCard
              label="向量数"
              :value="(selected?.chunks ?? 0).toLocaleString()"
              hint="按已就绪 Chunk 统计"
              icon="⬡"
              color="var(--q-primary-hover)"
            /><MetricCard
              label="存储容量"
              :value="selected?.storage ?? '—'"
              hint="服务端文件大小统计"
              icon="▱"
              color="var(--q-primary)"
            /><MetricCard
              label="最后构建时间"
              :value="selected?.updatedAt ?? '—'"
              hint="服务端更新时间"
              icon="◷"
              color="var(--q-primary-hover)"
            />
          </div>
          <div class="pipeline panel">
            <div class="panel-title">
              <strong>知识构建 Pipeline</strong
              ><a-button size="small" @click="activeNav = '知识构建 Pipeline'">查看 Pipeline 详情</a-button>
            </div>
            <div class="pipeline-steps">
              <template v-for="(step, index) in pipelineSteps.slice(0, 5)" :key="step.id"
                ><div class="pipeline-step">
                  <span>{{ index + 1 }}</span
                  ><strong>{{ step.label }}</strong
                  ><small>{{
                    step.status === 'completed'
                      ? `成功 ${step.count}　失败 0`
                      : step.status === 'running'
                        ? `处理中 ${step.count}`
                        : '等待执行'
                  }}</small>
                </div>
                <b v-if="index < 4">→</b></template
              >
            </div>
          </div>
        </template>
      </section>

      <aside class="knowledge-info panel">
        <h3>知识库信息</h3>
        <div class="info-block">
          <span>知识库名称</span><strong>{{ selected?.name ?? '—' }}</strong>
        </div>
        <div class="info-block">
          <span>知识库 ID</span><strong>{{ selected?.id ?? '—' }}</strong>
        </div>
        <div class="info-block">
          <span>创建时间</span><strong>{{ selected?.createdAt ?? '—' }}</strong>
        </div>
        <div class="info-block">
          <span>描述</span><strong>{{ selected?.description ?? '—' }}</strong>
        </div>
        <h3>检索配置</h3>
        <div class="config-list">
          <p>
            向量模型 <b>{{ selected?.embeddingModel ?? '—' }}</b>
          </p>
          <p>
            分块策略 <b>{{ String(selected?.chunkConfig?.strategy ?? '服务端未配置') }}</b>
          </p>
          <p>
            分块大小 <b>{{ selected?.chunkConfig?.size ?? '—' }}</b>
          </p>
          <p>
            重叠大小 <b>{{ selected?.chunkConfig?.overlap ?? '—' }}</b>
          </p>
          <p>相似度阈值 <b>服务端默认</b></p>
          <p>
            Top K <b>{{ selected?.retrievalConfig?.top_k ?? retrievalTopK }}</b>
          </p>
          <p>
            向量维度 <b>{{ selected?.embeddingDimension ?? '服务端未提供' }}</b>
          </p>
          <p>
            Rerank 模型 <b>{{ selected?.rerankModel ?? '服务端未提供' }}</b>
          </p>
          <p>
            索引版本 <b>{{ selected?.indexVersion ?? '服务端未提供' }}</b>
          </p>
          <p v-if="selected?.degraded" class="degraded-notice">
            检索状态 <b>{{ selected.degradedReason ?? '降级，服务端未提供原因' }}</b>
          </p>
        </div>
        <a-button block @click="activeNav = '检索测试'">打开检索测试　›</a-button>
        <div class="storage-chart">
          <h3>存储使用</h3>
          <div class="mini-ring" />
          <span>服务端统计：{{ selected?.storage ?? '—' }}</span>
        </div>
      </aside>
    </div>
    <a-modal
      v-model:open="baseModalOpen"
      :title="editingBaseId ? '设置知识库' : '新建知识库'"
      ok-text="保存知识库"
      cancel-text="取消"
      @ok="saveBase"
      ><a-form layout="vertical"
        ><a-form-item label="名称"><a-input v-model:value="baseForm.name" placeholder="例如：区域地质背景库" /></a-form-item
        ><a-form-item label="描述"><a-textarea v-model:value="baseForm.description" :rows="3" /></a-form-item
        ><a-form-item label="Embedding 模型"
          ><a-select
            v-model:value="baseForm.embeddingModel"
            disabled
            :options="['text-embedding-v4'].map((value) => ({ label: `${value}（Qwen）`, value }))" /></a-form-item></a-form
    ></a-modal>
  </AppLayout>
</template>

<style scoped lang="scss">
.knowledge-page {
  display: grid;
  height: 100%;
  min-height: 0;
  grid-template-columns: 205px minmax(650px, 1fr) 275px;
  gap: 9px;
  padding: 9px;
}
.knowledge-sidebar,
.knowledge-info {
  min-height: 0;
  overflow: auto;
  padding: 17px 12px;
  box-shadow: none;
}
.knowledge-sidebar h2 {
  margin: 0 0 18px 5px;
  font-size: 17px;
}
.knowledge-sidebar button {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 10px;
  margin: 3px 0;
  padding: 11px 10px;
  border: 0;
  border-radius: 7px;
  color: var(--q-text-secondary);
  background: transparent;
  text-align: left;
  cursor: pointer;
}
.knowledge-sidebar button.active,
.knowledge-sidebar button:hover {
  color: var(--q-text-on-primary);
  background: var(--q-sidebar-item-active);
}
.sidebar-collapse {
  margin-top: auto;
  padding: 12px 8px;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-secondary);
}
.knowledge-content {
  min-width: 0;
  overflow: auto;
  padding: 15px 4px;
}
.knowledge-meta {
  display: flex;
  gap: 20px;
  align-items: center;
  margin-top: -12px;
  margin-bottom: 15px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(125px, 1fr));
  gap: 9px;
}
.pipeline,
.documents-panel,
.pipeline-detail,
.config-card,
.retrieval-input,
.retrieval-results {
  margin-top: 14px;
  padding: 13px;
  box-shadow: none;
}
.panel-title,
.pipeline-detail-head,
.results-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
  color: var(--q-text-primary);
}
.panel-title > div {
  display: flex;
  gap: 7px;
}
.panel-title .ant-input {
  width: 180px;
}
.document-toolbar > div:first-child {
  align-items: baseline;
}
.document-base-select {
  width: 220px;
}
.pipeline-steps,
.pipeline-flow {
  display: flex;
  align-items: center;
  gap: 8px;
  overflow-x: auto;
}
.pipeline-step,
.pipeline-node {
  display: flex;
  min-width: 120px;
  flex-direction: column;
  gap: 5px;
  padding: 12px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  background: var(--q-bg-surface-raised);
}
.pipeline-step span,
.pipeline-node > span {
  display: grid;
  width: 22px;
  height: 22px;
  place-items: center;
  border-radius: 50%;
  color: var(--q-text-on-primary);
  background: var(--q-primary);
  font-size: var(--q-meta-size);
}
.pipeline-step strong,
.pipeline-node strong {
  color: var(--q-text-body);
  font-size: 12px;
}
.pipeline-step small,
.pipeline-node em {
  color: var(--q-success);
  font-size: var(--q-meta-size);
  font-style: normal;
}
.pipeline-steps > b,
.pipeline-node-wrap > b {
  color: var(--q-text-secondary);
  font-size: 20px;
  font-weight: 400;
}
.pipeline-detail-head p {
  margin: 5px 0 0;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.pipeline-node-wrap {
  display: flex;
  align-items: center;
}
.pipeline-node {
  min-width: 150px;
  min-height: 120px;
}
.pipeline-node.running {
  border-color: var(--q-warning);
}
.pipeline-node.pending {
  opacity: 0.62;
}
.pipeline-config-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
}
.config-card h3 {
  margin: 0 0 15px;
  color: var(--q-text-primary);
  font-size: 14px;
}
.config-card label {
  display: block;
  margin: 11px 0;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.config-card label .ant-select,
.config-card label .ant-input {
  display: block;
  width: 100%;
  margin-top: 6px;
}
.config-card :deep(.ant-checkbox-wrapper) {
  display: block;
  margin: 9px 0;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
.metadata-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.metadata-tags span {
  padding: 5px 7px;
  border-radius: 4px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: var(--q-meta-size);
}
.config-card p {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
  line-height: 1.7;
}
.config-line {
  display: flex;
  justify-content: space-between;
  padding: 10px 0;
  border-bottom: 1px solid var(--q-border);
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.config-line b {
  color: var(--q-text-primary);
  font-weight: 400;
}
table {
  width: 100%;
  border-collapse: collapse;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
th,
td {
  padding: 11px 7px;
  border-bottom: 1px solid var(--q-border);
  text-align: left;
}
th {
  color: var(--q-text-primary);
  font-weight: 500;
  background: var(--q-table-header-bg);
}
td:first-child {
  color: var(--q-text-primary);
}
td .anticon {
  color: var(--q-primary-hover);
}
td .ant-btn {
  margin-right: 3px;
  padding: 0 5px;
  font-size: var(--q-meta-size);
}
.knowledge-info h3 {
  margin: 5px 0 17px;
  color: var(--q-text-primary);
  font-size: 14px;
}
.info-block {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 10px 0;
  border-bottom: 1px solid var(--q-border);
}
.info-block span,
.config-list p {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.info-block strong {
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
  font-weight: 400;
  line-height: 1.5;
}
.knowledge-info h3:nth-of-type(2) {
  margin-top: 22px;
}
.config-list p {
  display: flex;
  justify-content: space-between;
  margin: 10px 0;
}
.config-list b {
  color: var(--q-text-body);
  font-weight: 400;
}
.storage-chart {
  margin-top: 25px;
  padding-top: 16px;
  border-top: 1px solid var(--q-border);
}
.mini-ring {
  width: 100px;
  height: 100px;
  margin: 17px auto;
  border: 13px solid var(--q-chart-blue);
  border-right-color: var(--q-progress-track);
  border-radius: 50%;
}
.storage-chart > span {
  display: block;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
  text-align: center;
}
.retrieval-layout {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: 12px;
}
.retrieval-input h3,
.retrieval-results h3 {
  margin: 0;
  color: var(--q-text-primary);
  font-size: 14px;
}
.retrieval-options {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 7px;
  margin: 10px 0;
}
.retrieval-options .ant-select {
  grid-column: 1 / -1;
}
.retrieval-empty {
  display: grid;
  min-height: 280px;
  place-items: center;
  color: var(--q-text-secondary);
  font-size: 12px;
}
.results-head span {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.retrieval-result {
  display: flex;
  gap: 11px;
  padding: 13px 0;
  border-top: 1px solid var(--q-border);
}
.result-score {
  display: flex;
  width: 42px;
  height: 42px;
  flex-direction: column;
  place-content: center;
  border: 1px solid var(--q-primary);
  border-radius: 8px;
  color: var(--q-primary-hover);
  font-size: 15px;
  text-align: center;
}
.result-score small {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.result-main {
  min-width: 0;
  flex: 1;
}
.result-main > strong,
.result-main > small {
  display: block;
}
.result-main > strong {
  color: var(--q-text-primary);
  font-size: 12px;
}
.result-main > small {
  margin-top: 4px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.result-main p {
  margin: 8px 0;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
  line-height: 1.6;
}
.result-main .ant-btn {
  margin-right: 5px;
  font-size: var(--q-meta-size);
}
.chunk-summary {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 9px;
}
.chunk-summary :deep(.metric-card) {
  margin: 0;
}
.metadata-layout,
.settings-grid {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: 12px;
}
.metadata-layout .config-card,
.settings-grid .config-card {
  margin-top: 14px;
}
.metadata-field-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 0;
  border-bottom: 1px solid var(--q-border);
}
.metadata-field-row .ant-select {
  width: 110px;
}
.coverage-bar {
  width: 90px;
  height: 6px;
  overflow: hidden;
  border-radius: 5px;
  background: var(--q-progress-track);
}
.coverage-bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--q-success);
}
.server-default {
  grid-column: 1 / -1;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.mutation-error {
  margin: 0 0 10px;
  color: var(--q-error);
  font-size: var(--q-meta-size);
}
@media (max-width: 1280px) {
  .knowledge-page {
    grid-template-columns: 180px minmax(0, 1fr) 235px;
  }
  .metric-grid {
    grid-template-columns: repeat(3, minmax(120px, 1fr));
  }
  .pipeline-config-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
@media (max-width: 1080px) {
  .knowledge-page {
    grid-template-columns: 170px minmax(0, 1fr);
  }
  .knowledge-info {
    display: none;
  }
  .metric-grid,
  .chunk-summary {
    grid-template-columns: repeat(2, minmax(120px, 1fr));
  }
}
.base-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 9px;
  margin: 14px 0;
}
.base-card {
  min-height: 145px;
  padding: 13px;
  border: 1px solid var(--q-border);
  color: inherit;
  text-align: left;
  cursor: pointer;
}
.base-card:hover,
.base-card.selected {
  border-color: var(--q-card-selected-border);
}
.base-card-head,
.base-card footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.base-card-head :deep(.anticon) {
  color: var(--q-primary-hover);
  font-size: 20px;
}
.base-card h3 {
  margin: 14px 0 6px;
  color: var(--q-text-primary);
  font-size: 13px;
}
.base-card p {
  min-height: 32px;
  margin: 0 0 10px;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
  line-height: 1.6;
}
.base-card footer {
  padding-top: 9px;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.base-card footer button {
  padding: 0;
  border: 0;
  color: var(--q-primary-hover);
  background: transparent;
  cursor: pointer;
}
.base-card footer button:hover {
  color: var(--q-text-on-primary);
}
/* Retrieval and knowledge-management text must remain readable on the dark workspace. */
.knowledge-sidebar button {
  color: var(--q-text-body);
}
.sidebar-collapse {
  color: var(--q-text-secondary);
}
.knowledge-meta {
  color: var(--q-text-secondary);
  font-size: 12px;
}
.panel-title,
.pipeline-detail-head,
.results-head {
  color: var(--q-text-primary);
}
.pipeline-step strong,
.pipeline-node strong {
  color: var(--q-text-primary);
}
.pipeline-step small,
.pipeline-node em {
  color: var(--q-success);
}
.pipeline-steps > b,
.pipeline-node-wrap > b {
  color: var(--q-text-secondary);
}
.pipeline-detail-head p {
  color: var(--q-text-secondary);
  font-size: 12px;
}
.config-card h3 {
  color: var(--q-text-primary);
}
.config-card label {
  color: var(--q-text-body);
  font-size: 12px;
}
.config-card :deep(.ant-checkbox-wrapper) {
  color: var(--q-text-body);
  font-size: 12px;
}
.metadata-tags span {
  color: var(--q-primary-hover);
  font-size: var(--q-meta-size);
}
.config-card p {
  color: var(--q-text-secondary);
  font-size: 12px;
}
.config-line {
  color: var(--q-text-secondary);
  font-size: 12px;
}
.config-line b {
  color: var(--q-text-primary);
}
table {
  color: var(--q-text-body);
  font-size: 12px;
}
th {
  color: var(--q-text-primary);
}
td:first-child {
  color: var(--q-text-primary);
}
.knowledge-info h3 {
  color: var(--q-text-primary);
}
.info-block span,
.config-list p {
  color: var(--q-text-secondary);
  font-size: 12px;
}
.info-block strong {
  color: var(--q-text-body);
  font-size: 12px;
}
.config-list b {
  color: var(--q-text-primary);
}
.storage-chart > span {
  color: var(--q-text-secondary);
  font-size: 12px;
}
.retrieval-input h3,
.retrieval-results h3 {
  color: var(--q-text-primary);
  font-size: 15px;
}
.retrieval-empty {
  padding: 20px;
  color: var(--q-text-secondary);
  font-size: 13px;
  text-align: center;
}
.results-head span {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.result-score {
  color: var(--q-primary-hover);
}
.result-score small {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.result-main > strong {
  color: var(--q-text-primary);
  font-size: 13px;
}
.result-main > small {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.result-main p {
  color: var(--q-text-body);
  font-size: 12px;
}
.server-default {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}

/* Shared three-column rhythm for the knowledge workspace. */
.knowledge-page {
  grid-template-columns: minmax(200px, var(--q-sidebar-width)) minmax(0, 1fr) minmax(260px, var(--q-context-width));
  gap: var(--q-space-4);
  padding: var(--q-space-4);
}
.knowledge-sidebar,
.knowledge-info {
  padding: var(--q-space-5) var(--q-space-4);
  border-radius: var(--q-radius);
}
.knowledge-sidebar button.active,
.knowledge-sidebar button:hover {
  color: var(--q-sidebar-item-active-text);
}
.knowledge-content {
  padding: var(--q-space-5) var(--q-space-2);
}
.metric-grid {
  grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
  gap: var(--q-space-3);
}
.pipeline,
.documents-panel,
.pipeline-detail,
.config-card,
.retrieval-input,
.retrieval-results {
  padding: var(--q-space-4);
  border-radius: var(--q-radius);
}
.panel-title,
.pipeline-detail-head,
.results-head {
  flex-wrap: wrap;
}
.base-grid {
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: var(--q-space-3);
}
@media (max-width: 1280px) {
  .knowledge-page {
    grid-template-columns: 200px minmax(0, 1fr) 280px;
  }
}
@media (max-width: 1080px) {
  .knowledge-page {
    grid-template-columns: var(--q-sidebar-width) minmax(0, 1fr);
  }
}
@media (max-width: 760px) {
  .knowledge-page {
    display: block;
    padding: 12px;
  }

  .knowledge-sidebar {
    max-height: none;
    margin-bottom: 12px;
  }

  .knowledge-content {
    padding: 8px 0 20px;
  }

  .knowledge-info {
    display: none;
  }
}
</style>
