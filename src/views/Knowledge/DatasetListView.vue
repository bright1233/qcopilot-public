<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { DeleteOutlined, EditOutlined, FileTextOutlined, PlusOutlined, SearchOutlined, SettingOutlined } from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import { useKnowledgeStore } from '@/stores/knowledge'
import { useProjectStore } from '@/stores/project'
import type { KnowledgeBase } from '@/types'

const router = useRouter()
const knowledgeStore = useKnowledgeStore()
const projectStore = useProjectStore()
const search = ref('')
const loading = ref(false)
const error = ref('')

const datasets = computed(() => {
  const query = search.value.trim().toLowerCase()
  return knowledgeStore.bases.filter((item) => !query || `${item.name} ${item.description}`.toLowerCase().includes(query))
})

const load = async (): Promise<void> => {
  loading.value = true
  error.value = ''
  try {
    if (!projectStore.loaded) await projectStore.loadProjects()
    await knowledgeStore.load(projectStore.currentProject?.id)
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : '知识库加载失败'
  } finally {
    loading.value = false
  }
}

const openDataset = (item: KnowledgeBase): void => {
  void router.push(`/knowledge/${item.id}/documents`)
}

const statusLabel = (item: KnowledgeBase): string => {
  if (item.status === '已发布') return '可用'
  if (item.status === '构建中') return '索引中'
  return '未配置'
}

onMounted(() => void load())
</script>

<template>
  <AppLayout>
    <div class="dify-knowledge-page">
      <header class="dify-page-header">
        <div>
          <div class="dify-breadcrumb">知识库</div>
          <h1>知识库</h1>
          <p>管理可被应用和工作流检索的知识资源。</p>
        </div>
        <button class="dify-primary-button" type="button" @click="router.push('/knowledge/create')"><PlusOutlined />创建知识库</button>
      </header>

      <div class="dify-toolbar">
        <label class="dify-search">
          <SearchOutlined />
          <input v-model="search" type="search" placeholder="搜索知识库" />
        </label>
        <span class="dify-toolbar-count">{{ datasets.length }} 个知识库</span>
      </div>

      <div v-if="error" class="dify-alert error">{{ error }} <button type="button" @click="load">重试</button></div>
      <div v-else-if="loading" class="dify-state">正在加载知识库…</div>
      <div v-else-if="!datasets.length" class="dify-empty-state">
        <div class="dify-empty-icon"><FileTextOutlined /></div>
        <h2>{{ search ? '没有匹配的知识库' : '还没有知识库' }}</h2>
        <p>{{ search ? '尝试更换搜索关键词。' : '创建一个知识库，开始管理文档和检索配置。' }}</p>
        <button v-if="!search" class="dify-primary-button" type="button" @click="router.push('/knowledge/create')">
          <PlusOutlined />创建知识库
        </button>
      </div>
      <div v-else class="dify-dataset-grid">
        <article v-for="item in datasets" :key="item.id" class="dify-dataset-card" @click="openDataset(item)">
          <div class="dify-card-topline">
            <span class="dify-dataset-icon"><FileTextOutlined /></span>
            <div class="dify-card-actions" @click.stop>
              <button type="button" title="设置" @click="router.push(`/knowledge/${item.id}/settings`)"><SettingOutlined /></button>
              <button type="button" title="编辑" @click="router.push(`/knowledge/${item.id}/settings`)"><EditOutlined /></button>
              <button type="button" title="停用" @click="knowledgeStore.disableBase(item.id)"><DeleteOutlined /></button>
            </div>
          </div>
          <h2>{{ item.name }}</h2>
          <p class="dify-dataset-description">{{ item.description || '暂无描述' }}</p>
          <div class="dify-dataset-meta">
            <span>{{ item.documents }} 个文档</span>
            <span>{{ item.chunks }} 个分段</span>
            <span class="dify-status" :class="item.status === '已发布' ? 'ready' : item.status === '构建中' ? 'running' : 'draft'">
              <i />{{ statusLabel(item) }}
            </span>
          </div>
          <div class="dify-dataset-footer">
            <span>Embedding：{{ item.embeddingModel || '未配置' }}</span>
            <span>{{ item.updatedAt }}</span>
          </div>
        </article>
      </div>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.dify-knowledge-page {
  height: 100%;
  overflow: auto;
  padding: 32px 0 48px;
  color: var(--q-kb-text);
  background: var(--q-kb-page);
}
.dify-page-header,
.dify-toolbar,
.dify-card-topline,
.dify-dataset-meta,
.dify-dataset-footer {
  display: flex;
  align-items: center;
}
.dify-page-header,
.dify-toolbar,
.dify-dataset-grid,
.dify-state,
.dify-empty-state,
.dify-alert {
  width: min(calc(100% - 64px), var(--q-page-max));
  max-width: var(--q-kb-content-max);
}
.dify-page-header {
  justify-content: space-between;
  margin: 0 auto 24px;
}
.dify-breadcrumb {
  margin-bottom: 10px;
  color: var(--q-kb-text-muted);
  font-size: 12px;
}
h1 {
  margin: 0 0 6px;
  color: var(--q-kb-heading);
  font-size: 26px;
  font-weight: 600;
}
.dify-page-header p {
  margin: 0;
  color: var(--q-kb-text-secondary);
  font-size: 13px;
}
.dify-primary-button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-height: 38px;
  padding: 0 14px;
  border: 1px solid var(--q-kb-primary);
  border-radius: 8px;
  color: var(--q-kb-on-primary);
  background: var(--q-kb-primary);
  font-size: 13px;
  cursor: pointer;
}
.dify-primary-button:hover {
  background: var(--q-kb-primary-hover);
}
.dify-toolbar {
  gap: 14px;
  margin: 0 auto 20px;
}
.dify-search {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 320px;
  height: 38px;
  padding: 0 11px;
  border: 1px solid var(--q-kb-border-strong);
  border-radius: 8px;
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
  font-size: 13px;
}
.dify-toolbar-count {
  color: var(--q-kb-text-secondary);
  font-size: 12px;
}
.dify-dataset-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 16px;
  margin: 0 auto;
}
.dify-dataset-card {
  min-height: 220px;
  padding: 20px;
  border: 1px solid var(--q-kb-border);
  border-radius: 10px;
  background: var(--q-kb-surface);
  box-shadow: 0 1px 2px var(--q-kb-shadow-color);
  cursor: pointer;
  transition:
    border-color 0.15s,
    box-shadow 0.15s;
}
.dify-dataset-card:hover {
  border-color: var(--q-kb-border-strong);
  box-shadow: 0 4px 12px var(--q-kb-shadow-hover-color);
}
.dify-card-topline {
  justify-content: space-between;
}
.dify-dataset-icon {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border-radius: 7px;
  color: var(--q-kb-primary);
  background: var(--q-kb-primary-soft);
  font-size: 17px;
}
.dify-card-actions {
  display: flex;
  gap: 2px;
}
.dify-card-actions button {
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 5px;
  color: var(--q-kb-text-muted);
  background: transparent;
  cursor: pointer;
}
.dify-card-actions button:hover {
  color: var(--q-kb-text);
  background: var(--q-kb-surface-subtle);
}
.dify-card-actions button:active {
  transform: translateY(1px);
}
.dify-dataset-card h2 {
  overflow: hidden;
  margin: 16px 0 6px;
  color: var(--q-kb-heading);
  font-size: 17px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dify-dataset-description {
  height: 36px;
  overflow: hidden;
  margin: 0;
  color: var(--q-kb-text-secondary);
  font-size: 12px;
  line-height: 18px;
}
.dify-dataset-meta {
  gap: 12px;
  margin-top: 17px;
  color: var(--q-kb-text-secondary);
  font-size: var(--q-meta-size);
}
.dify-status {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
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
.dify-dataset-footer {
  justify-content: space-between;
  gap: 8px;
  margin-top: 20px;
  padding-top: 13px;
  border-top: 1px solid var(--q-kb-border);
  color: var(--q-kb-text-muted);
  font-size: var(--q-meta-size);
}
.dify-dataset-footer span:first-child {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dify-state,
.dify-empty-state {
  margin: 80px auto;
  text-align: center;
  color: var(--q-kb-text-secondary);
}
.dify-empty-state {
  padding: 72px 24px;
  border: 1px dashed var(--q-kb-border-strong);
  border-radius: 10px;
  background: var(--q-kb-surface);
}
.dify-empty-icon {
  display: grid;
  width: 48px;
  height: 48px;
  margin: 0 auto 14px;
  place-items: center;
  border-radius: 50%;
  color: var(--q-kb-primary);
  background: var(--q-kb-primary-soft);
  font-size: 22px;
}
.dify-empty-state h2 {
  margin: 0 0 8px;
  color: var(--q-kb-text);
  font-size: 16px;
}
.dify-empty-state p {
  margin: 0 0 20px;
  font-size: 13px;
}
.dify-alert {
  margin: 0 auto 18px;
  padding: 10px 12px;
  border-radius: 6px;
  font-size: 12px;
}
.dify-alert.error {
  border: 1px solid var(--q-kb-error-border);
  color: var(--q-kb-error);
  background: var(--q-kb-error-bg);
}
.dify-alert button {
  margin-left: 8px;
  border: 0;
  color: inherit;
  background: transparent;
  cursor: pointer;
  text-decoration: underline;
}
@media (max-width: 720px) {
  .dify-knowledge-page {
    padding: 24px 0;
  }
  .dify-page-header,
  .dify-toolbar,
  .dify-dataset-grid,
  .dify-state,
  .dify-empty-state,
  .dify-alert {
    width: calc(100% - 32px);
  }
  .dify-page-header {
    align-items: flex-start;
    gap: 18px;
    flex-direction: column;
  }
  .dify-toolbar {
    align-items: stretch;
    flex-direction: column;
  }
  .dify-search {
    width: 100%;
  }
  .dify-dataset-grid {
    grid-template-columns: 1fr;
  }
}
@media (min-width: 721px) and (max-width: 1439px) {
  .dify-dataset-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .dify-page-header {
    align-items: flex-start;
    gap: 18px;
  }
  .dify-primary-button {
    flex: 0 0 auto;
  }
}
@media (max-width: 760px) {
  .dify-page-header,
  .dify-toolbar,
  .dify-dataset-grid,
  .dify-state,
  .dify-empty-state,
  .dify-alert {
    width: calc(100% - 24px);
  }
}
</style>
