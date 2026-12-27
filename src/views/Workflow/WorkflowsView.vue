<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { CopyOutlined, PlusOutlined, SearchOutlined, SettingOutlined } from '@ant-design/icons-vue'
import { RouterLink } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useWorkflowStore } from '@/stores/workflow'
import { useProjectStore } from '@/stores/project'
import { useAuthStore } from '@/stores/auth'

const store = useWorkflowStore()
const projectStore = useProjectStore()
const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const search = ref(String(route.query.q ?? ''))
const scenarioFilter = ref('')
const workflowTabSlugs: Record<string, string> = {
  我的工作流: 'mine',
  公共工作流: 'public',
  模板: 'templates',
  已归档: 'archived',
  执行记录: 'executions',
}
const workflowTabsBySlug = Object.fromEntries(Object.entries(workflowTabSlugs).map(([label, slug]) => [slug, label])) as Record<
  string,
  string
>
const tab = ref(workflowTabsBySlug[String(route.query.section)] ?? '我的工作流')
const tabs = ['我的工作流', '公共工作流', '模板', '已归档', '执行记录']
const currentUserKeys = computed(() => new Set([authStore.user?.id, authStore.user?.name, authStore.user?.email, 'admin'].filter(Boolean)))
const filtered = computed(() =>
  store.workflows.filter((item) => {
    const matchesSearch = item.name.includes(search.value)
    const matchesScenario = !scenarioFilter.value || (item.scenarioTags ?? []).includes(scenarioFilter.value)
    if (tab.value === '已归档') return matchesSearch && matchesScenario && item.status === '已归档'
    if (item.status === '已归档') return false
    const isOwner = item.ownerId ? currentUserKeys.value.has(item.ownerId) : currentUserKeys.value.has(item.creator)
    const isTemplate = item.isTemplate === true
    if (tab.value === '我的工作流') return matchesSearch && matchesScenario && isOwner && !isTemplate
    if (tab.value === '公共工作流') return matchesSearch && matchesScenario && !isOwner && !isTemplate && item.visibility !== 'private'
    if (tab.value === '模板') return matchesSearch && matchesScenario && isTemplate
    return matchesSearch && matchesScenario
  }),
)
const scenarios = computed(() => [...new Set(store.workflows.flatMap((item) => item.scenarioTags ?? []))].sort())
watch(tab, (value) => {
  const slug = workflowTabSlugs[value]
  if (slug && route.query.section !== slug) void router.replace({ query: { ...route.query, section: slug } })
})
watch(
  () => route.query.section,
  (value) => {
    const next = workflowTabsBySlug[String(value ?? '')]
    if (next && next !== tab.value) tab.value = next
  },
)
watch(search, (value) => {
  const nextQuery = { ...route.query }
  if (value) nextQuery.q = value
  else delete nextQuery.q
  if (String(route.query.q ?? '') !== value) void router.replace({ query: nextQuery })
})
const workflowLocation = (path: string) => ({ path, query: { returnTo: route.fullPath } })
const executionLocation = (workflowId: string) => workflowLocation(`/workflows/${workflowId}/executions`)
const archive = async (workflowId: string): Promise<void> => {
  if (!window.confirm('确定归档这个工作流吗？归档后不会删除已有执行记录。')) return
  try {
    await store.archive(workflowId)
  } catch (error) {
    store.error = error instanceof Error ? error.message : '工作流归档失败'
  }
}
const copy = async (workflowId: string): Promise<void> => {
  try {
    await store.copy(workflowId)
  } catch (error) {
    store.error = error instanceof Error ? error.message : '工作流复制失败'
  }
}
const publish = async (workflowId: string): Promise<void> => {
  try {
    await store.publish(workflowId)
  } catch (error) {
    store.error = error instanceof Error ? error.message : '工作流发布失败'
  }
}
const restore = async (workflowId: string): Promise<void> => {
  try {
    await store.restore(workflowId)
  } catch (error) {
    store.error = error instanceof Error ? error.message : '工作流恢复失败'
  }
}
const loadForProject = async (): Promise<void> => {
  if (!projectStore.loaded) await projectStore.loadProjects()
  const projectId = projectStore.currentProject?.id
  if (projectId) await store.load(projectId, true)
}
onMounted(() => {
  void loadForProject()
})
watch(
  () => projectStore.currentProject?.id,
  (projectId, previousProjectId) => {
    if (projectId && projectId !== previousProjectId) void store.load(projectId, true)
  },
)
</script>

<template>
  <AppLayout>
    <div class="workflows-page">
      <PageHeader
        eyebrow="WORKFLOW STUDIO / 04"
        title="工作流管理"
        description="以可视化 DAG 组织地矿数据处理、空间分析、AI 推理与报告输出。"
        ><RouterLink :to="workflowLocation('/workflows/create')"
          ><a-button type="primary"><PlusOutlined />新建工作流</a-button></RouterLink
        ></PageHeader
      >
      <a-alert v-if="store.error" type="error" :message="store.error" show-icon />
      <div class="workflow-toolbar">
        <div class="workflow-tab-scroll">
          <button v-for="item in tabs" :key="item" type="button" :class="{ active: tab === item }" @click="tab = item">{{ item }}</button>
        </div>
        <div class="workflow-search">
          <a-input v-model:value="search" placeholder="搜索工作流名称" size="small">
            <template #prefix><SearchOutlined /></template>
          </a-input>
        </div>
        <a-select v-model:value="scenarioFilter" allow-clear placeholder="业务场景" size="small" style="width: 170px">
          <a-select-option v-for="item in scenarios" :key="item" :value="item">{{ item }}</a-select-option>
        </a-select>
      </div>
      <div v-if="tab !== '执行记录'" class="workflow-grid">
        <RouterLink
          v-for="workflow in filtered"
          :key="workflow.id"
          class="workflow-card panel"
          :to="workflowLocation(`/workflows/${workflow.id}/edit`)"
        >
          <div class="card-top"><span class="workflow-icon">⌘</span><StatusTag :value="workflow.status" /></div>
          <h3>{{ workflow.name }}</h3>
          <p>{{ workflow.description }}</p>
          <div class="workflow-meta">
            <span>{{ workflow.category }}</span
            ><span>{{ workflow.nodes }} 个节点</span>
          </div>
          <div v-if="workflow.scenarioTags?.length" class="workflow-tags">
            <StatusTag v-for="tag in workflow.scenarioTags" :key="tag" :value="tag" />
          </div>
          <footer>
            <span>更新于 {{ workflow.updatedAt }}</span
            ><span class="workflow-card-actions"
              ><a-button size="small" @click.prevent.stop="router.push(executionLocation(workflow.id))">查看</a-button
              ><a-button size="small" @click.prevent.stop="router.push(workflowLocation(`/workflows/${workflow.id}/edit`))">编辑</a-button
              ><a-button v-if="workflow.status === '已归档'" size="small" @click.prevent.stop="restore(workflow.id)">恢复</a-button
              ><a-button v-else size="small" @click.prevent.stop="void copy(workflow.id)"><CopyOutlined />复制</a-button
              ><a-button v-if="workflow.status === '草稿'" size="small" type="link" @click.prevent.stop="void publish(workflow.id)"
                >发布</a-button
              ><a-button v-if="workflow.status !== '已归档'" size="small" danger @click.prevent.stop="archive(workflow.id)"
                >归档</a-button
              ></span
            >
          </footer>
        </RouterLink>
        <div v-if="filtered.length === 0" class="empty-workflows panel">当前分类暂无工作流</div>
      </div>
      <div v-else class="execution-panel panel">
        <table v-if="store.executions.length">
          <thead>
            <tr>
              <th>执行 ID</th>
              <th>工作流</th>
              <th>状态</th>
              <th>开始时间</th>
              <th>耗时</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="execution in store.executions" :key="execution.id">
              <td>{{ execution.id }}</td>
              <td>{{ store.workflows.find((item) => item.id === execution.workflowId)?.name ?? '—' }}</td>
              <td><StatusTag :value="execution.status" /></td>
              <td>{{ execution.startedAt }}</td>
              <td>{{ execution.duration }}</td>
              <td><a-button size="small" @click="router.push(executionLocation(execution.workflowId))">查看日志</a-button></td>
            </tr>
          </tbody>
        </table>
        <div v-else class="empty-workflows">服务端暂无执行记录。</div>
      </div>
      <div class="workflow-tip panel">
        <SettingOutlined /><span>工作流定义与执行记录来自服务端 PostgreSQL/Celery；编辑器草稿需显式保存后才进入服务端执行链。</span>
      </div>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.workflows-page {
  height: 100%;
  overflow: auto;
  padding: 31px 5vw 48px;
}
.workflow-toolbar {
  display: flex;
  align-items: center;
  gap: 22px;
  max-width: var(--q-page-max);
  margin: 0 auto 20px;
  border-bottom: 1px solid var(--q-border);
}
.workflow-tab-scroll {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 22px;
  overflow-x: auto;
  overflow-y: hidden;
  white-space: nowrap;
}
.workflow-tab-scroll button {
  position: relative;
  padding: 11px 4px;
  border: 0;
  color: var(--q-text-secondary);
  background: transparent;
  cursor: pointer;
}
.workflow-tab-scroll button.active {
  color: var(--q-text-on-primary);
}
.workflow-tab-scroll button.active::after {
  position: absolute;
  right: 0;
  bottom: -1px;
  left: 0;
  height: 2px;
  border-radius: 2px;
  background: var(--q-primary);
  content: '';
}
.workflow-search {
  flex: 0 1 320px;
  min-width: 260px;
  padding-bottom: 6px;
}
.workflow-search :deep(.ant-input-affix-wrapper) {
  width: 100%;
}
.workflow-grid {
  display: grid;
  max-width: 1380px;
  grid-template-columns: repeat(4, minmax(190px, 1fr));
  gap: 14px;
  margin: 0 auto;
}
.workflow-card {
  display: block;
  padding: 17px;
  box-shadow: none;
  transition:
    transform 0.2s ease,
    border-color 0.2s ease;
}
.workflow-card:hover {
  border-color: var(--q-card-selected-border);
  transform: translateY(-2px);
}
.card-top,
.workflow-meta,
.workflow-card footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.workflow-icon {
  display: grid;
  width: 37px;
  height: 37px;
  place-items: center;
  border-radius: 10px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: 22px;
}
.workflow-card h3 {
  margin: 17px 0 7px;
  color: var(--q-text-primary);
  font-size: 14px;
}
.workflow-card p {
  height: 39px;
  margin: 0 0 14px;
  overflow: hidden;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
  line-height: 1.7;
}
.workflow-meta {
  justify-content: flex-start;
  gap: 12px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.workflow-meta span {
  padding: 3px 6px;
  border-radius: 3px;
  background: var(--q-code-bg);
}
.workflow-card footer {
  margin-top: 16px;
  padding-top: 11px;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.workflow-card footer b {
  color: var(--q-primary-hover);
  font-weight: 400;
}
.execution-panel {
  max-width: 1380px;
  margin: 0 auto;
  padding: 15px;
  box-shadow: none;
}
.execution-panel table {
  width: 100%;
  border-collapse: collapse;
  color: var(--q-text-body);
  font-size: 12px;
}
.execution-panel th,
.execution-panel td {
  padding: 13px;
  border-bottom: 1px solid var(--q-border);
  text-align: left;
}
.execution-panel th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
}
.workflow-tip {
  display: flex;
  max-width: 1380px;
  align-items: center;
  gap: 9px;
  margin: 28px auto 0;
  padding: 13px 16px;
  color: var(--q-text-secondary);
  box-shadow: none;
  font-size: var(--q-meta-size);
}
.workflow-tip :deep(.anticon) {
  color: var(--q-primary-hover);
}
.empty-workflows {
  grid-column: 1 / -1;
  padding: 42px;
  color: var(--q-text-secondary);
  text-align: center;
}
.workflow-card-actions {
  display: flex;
  gap: 5px;
}
.workflow-card-actions :deep(.ant-btn) {
  padding: 0 6px;
  font-size: var(--q-meta-size);
}

/* Theme/layout normalization: stable card density and independent tab/search layout. */
.workflows-page {
  padding: 24px clamp(20px, 4vw, 48px) 48px;
}
.workflows-page > :deep(.page-header) {
  max-width: var(--q-page-max);
  margin-right: auto;
  margin-left: auto;
}
.workflow-toolbar {
  gap: 24px;
}
.workflow-tab-scroll {
  flex: 1 1 auto;
  gap: 24px;
}
.workflow-tab-scroll button {
  flex: 0 0 auto;
  color: var(--q-text-secondary);
}
.workflow-tab-scroll button:hover {
  color: var(--q-text-primary);
}
.workflow-tab-scroll button.active {
  color: var(--q-primary-hover);
}
.workflow-tab-scroll button.active::after {
  background: var(--q-primary);
}
.workflow-search {
  flex: 0 1 320px;
  min-width: 260px;
}
.workflow-grid {
  max-width: var(--q-page-max);
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
}
.workflow-card {
  min-width: 0;
  min-height: 214px;
  border: 1px solid var(--q-border);
  background: var(--q-bg-surface);
}
.workflow-card:hover {
  border-color: var(--q-card-selected-border);
  background: var(--q-card-selected-bg);
}
.workflow-icon {
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.workflow-card h3 {
  color: var(--q-text-primary);
  font-size: 15px;
}
.workflow-card p {
  height: 44px;
  color: var(--q-text-body);
  font-size: var(--q-body-size);
}
.workflow-meta {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.workflow-meta span {
  background: var(--q-code-bg);
}
.workflow-card footer {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.workflow-card footer b {
  color: var(--q-primary-hover);
}
.workflow-card-actions :deep(.ant-btn) {
  font-size: 12px;
}
.execution-panel,
.workflow-tip {
  max-width: var(--q-page-max);
  border: 1px solid var(--q-border);
  border-radius: var(--q-radius);
  background: var(--q-bg-surface);
}
.execution-panel table {
  color: var(--q-text-body);
  font-size: var(--q-body-size);
}
.execution-panel {
  overflow: auto;
}
.execution-panel tbody tr:hover {
  background: var(--q-table-row-hover);
}
.execution-panel th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
}
.workflow-tip {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.workflow-tip :deep(.anticon) {
  color: var(--q-primary-hover);
}
.empty-workflows {
  color: var(--q-text-secondary);
}
@media (max-width: 1450px) {
  .workflow-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 900px) {
  .workflow-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 760px) {
  .workflows-page {
    padding: 16px 12px 32px;
  }
  .workflow-grid {
    grid-template-columns: 1fr;
  }
  .workflow-toolbar {
    display: block;
  }
  .workflow-tab-scroll {
    gap: 16px;
  }
  .workflow-search {
    width: 100%;
    padding: 0 0 12px;
  }
}
</style>
