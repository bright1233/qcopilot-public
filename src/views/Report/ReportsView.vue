<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  CopyOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EyeOutlined,
  FileTextOutlined,
  PlusOutlined,
  ReloadOutlined,
} from '@ant-design/icons-vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useReportStore } from '@/stores/report'
import { downloadReportArtifact, exportReport } from '@/services/report.service'
import type { ReportExportRecord } from '@/services/report.service'
import { useProjectStore } from '@/stores/project'
import { getStorageSummary, type StorageSummary } from '@/services/storage.service'

const router = useRouter()
const route = useRoute()
const store = useReportStore()
const projectStore = useProjectStore()
const reportTabSlugs: Record<string, string> = {
  我的报告: 'mine',
  模板管理: 'templates',
  报告任务: 'tasks',
  生成记录: 'generations',
  导出记录: 'exports',
}
const reportTabsBySlug = Object.fromEntries(Object.entries(reportTabSlugs).map(([label, slug]) => [slug, label])) as Record<string, string>
const tab = ref(reportTabsBySlug[String(route.query.section)] ?? '我的报告')
const selectedTemplate = ref('')
const isGenerating = ref(false)
const reportTabs = ['我的报告', '模板管理', '新建模板', '报告任务', '生成记录', '导出记录']
const activeTemplate = computed(() => store.templates.find((item) => item.id === selectedTemplate.value) ?? store.templates[0])
const selectedTaskId = ref('')
const activeTask = computed(() => store.tasks.find((task) => task.id === selectedTaskId.value) ?? store.tasks[0])
const viewTitle = computed(() => (tab.value === '我的报告' ? '模板库' : tab.value))
const generationError = ref('')
const storage = ref<StorageSummary>({
  usedBytes: 0,
  capacityBytes: null,
  usagePercent: null,
  status: 'unavailable',
  usedLabel: '—',
  capacityLabel: null,
  measurementBasis: '容量统计未加载',
})
const storageDescription = computed(() =>
  storage.value.capacityLabel ? `${storage.value.usedLabel} / ${storage.value.capacityLabel}` : `${storage.value.usedLabel}（容量未配置）`,
)
const storageWidth = computed(() => (storage.value.usagePercent === null ? '0%' : `${Math.min(storage.value.usagePercent, 100)}%`))
const generationRows = computed(() =>
  store.tasks.map((task) => ({
    id: task.id,
    reportId: task.reportId,
    name: task.name,
    status: task.status,
    progress: `${task.progress}%`,
    createdAt: task.createdAt,
  })),
)
const reportTaskRows = computed(() =>
  generationRows.value.filter((row) => ['规划中', '进行中', '已暂停', '等待依赖', '等待用户'].includes(row.status)),
)
const exportRows = computed(() => store.exports)
const templateEditorLocation = (path: string) => ({ path, query: { returnTo: route.fullPath } })

onMounted(async () => {
  if (!projectStore.loaded) await projectStore.loadProjects()
  await store.load(projectStore.currentProject?.id)
  try {
    storage.value = await getStorageSummary(projectStore.currentProject?.id)
  } catch {
    storage.value = { ...storage.value, measurementBasis: '容量统计暂不可用' }
  }
  if (!selectedTemplate.value) selectedTemplate.value = store.templates[0]?.id ?? ''
  selectedTaskId.value = store.tasks[0]?.id ?? ''
})
watch(
  () => projectStore.currentProject?.id,
  async (projectId, previousProjectId) => {
    if (!projectId || projectId === previousProjectId) return
    await store.load(projectId)
    selectedTaskId.value = store.tasks[0]?.id ?? ''
    storage.value = await getStorageSummary(projectId)
  },
)
const generate = async (): Promise<void> => {
  isGenerating.value = true
  generationError.value = ''
  try {
    const projectId = projectStore.currentProject?.id ?? projectStore.projects[0]?.id ?? ''
    if (!projectId) throw new Error('当前没有可用项目，无法生成报告')
    const plan = await store.createPlan({
      reportType: 'project_summary',
      templateId: activeTemplate.value?.id ?? selectedTemplate.value,
      projectId,
      userRequest: activeTask.value?.name ?? '生成项目综合技术报告',
    })
    await store.startGeneration({ planId: plan.planId, projectId })
    await store.load(projectStore.currentProject?.id)
  } catch (error) {
    generationError.value = error instanceof Error ? error.message : '报告生成请求失败'
  } finally {
    isGenerating.value = false
  }
}
const exportActive = async (): Promise<void> => {
  if (!activeTask.value) return
  generationError.value = ''
  try {
    const result = await exportReport(activeTask.value.id, 'docx')
    if (result.artifactId) await downloadReportArtifact(activeTask.value.id, result.artifactId)
    await store.load(projectStore.currentProject?.id)
  } catch (error) {
    generationError.value = error instanceof Error ? error.message : '报告导出失败'
  }
}
const downloadExport = async (row: ReportExportRecord): Promise<void> => {
  generationError.value = ''
  try {
    await downloadReportArtifact(row.runId, row.artifactId)
  } catch (error) {
    generationError.value = error instanceof Error ? error.message : '导出 Artifact 下载失败'
  }
}
const openReport = (reportId: string): void => {
  void router.push(`/reports/${reportId}`)
}
const selectTab = (item: string): void => {
  if (item === '新建模板') {
    void router.push(templateEditorLocation('/reports/templates/create'))
    return
  }
  tab.value = item
}
watch(tab, (value) => {
  const slug = reportTabSlugs[value]
  if (slug && route.query.section !== slug) void router.replace({ query: { ...route.query, section: slug } })
})
watch(
  () => route.query.section,
  (value) => {
    const next = reportTabsBySlug[String(value ?? '')]
    if (next && next !== tab.value) tab.value = next
  },
)
const copyTemplate = async (templateId: string): Promise<void> => {
  try {
    await store.copyTemplate(templateId)
  } catch (error) {
    generationError.value = error instanceof Error ? error.message : '模板复制失败'
  }
}
const archiveTemplate = async (templateId: string): Promise<void> => {
  if (!window.confirm('确定归档这个报告模板吗？归档后不会删除已有报告。')) return
  try {
    await store.archiveTemplate(templateId)
  } catch (error) {
    generationError.value = error instanceof Error ? error.message : '模板归档失败'
  }
}
</script>

<template>
  <AppLayout>
    <div class="reports-page">
      <aside class="report-sidebar panel">
        <div class="report-brand"><FileTextOutlined /><strong>报告中心</strong></div>
        <button v-for="item in reportTabs" :key="item" type="button" :class="{ active: tab === item }" @click="selectTab(item)">
          {{ item }}
        </button>
        <div class="report-storage">
          <strong>存储空间</strong>
          <div><i :style="{ width: storageWidth }" /></div>
          <span>{{ storageDescription }}</span
          ><small>{{ storage.measurementBasis }}</small>
        </div>
      </aside>
      <section class="report-content">
        <PageHeader
          eyebrow="REPORT CENTER / 05"
          :title="viewTitle"
          description="管理报告模板、生成任务与导出记录，支持项目数据和 AI 分析结果绑定。"
          ><a-button :loading="store.loading" @click="store.load(projectStore.currentProject?.id)"><ReloadOutlined />刷新</a-button
          ><a-button type="primary" @click="selectTab('新建模板')"><PlusOutlined />新建模板</a-button></PageHeader
        >
        <a-alert v-if="generationError" type="warning" show-icon :message="generationError" closable @close="generationError = ''" />

        <template v-if="tab === '我的报告'">
          <div class="template-grid">
            <button
              v-for="template in store.templates"
              :key="template.id"
              type="button"
              class="template-card panel"
              :class="{ selected: selectedTemplate === template.id }"
              @click="selectedTemplate = template.id"
            >
              <div class="template-icon" :style="{ color: template.color, background: `${template.color}22` }">▤</div>
              <StatusTag :value="template.status" />
              <h3>{{ template.name }}</h3>
              <p>适用于{{ template.type }}项目的报告编制与数据分析。</p>
              <footer>更新：{{ template.updatedAt }}　章节：{{ template.chapters }}</footer></button
            ><RouterLink class="template-card new-template panel" :to="templateEditorLocation('/reports/templates/create')"
              ><PlusOutlined /><strong>新建模板</strong><small>从空白创建或导入模板</small></RouterLink
            >
          </div>
          <div v-if="activeTask" class="report-task panel">
            <div class="task-head">
              <div class="task-document">
                <span><FileTextOutlined /></span>
                <div>
                  <h2>{{ activeTask.name }}</h2>
                  <p>基于模板：{{ activeTask.template }}　创建时间：{{ activeTask.createdAt }}　任务 ID：{{ activeTask.id }}</p>
                </div>
              </div>
              <div>
                <a-button size="small" @click="openReport(activeTask.reportId ?? activeTask.id)"><EyeOutlined />查看详情</a-button
                ><a-button size="small" @click="exportActive"><DownloadOutlined />导出 Word</a-button>
              </div>
            </div>
            <div class="progress-row">
              <span>整体进度</span>
              <div class="progress-bar"><i :style="{ width: `${activeTask.progress}%` }" /></div>
              <strong>{{ activeTask.progress }}%</strong>
            </div>
            <div class="steps">
              <div
                v-for="(step, index) in ['收集数据', '生成章节', '质量检查', '生成文档']"
                :key="step"
                class="report-step"
                :class="{ active: index === 1 && activeTask.status === '进行中', done: activeTask.progress >= (index + 1) * 25 }"
              >
                <span>{{ activeTask.progress >= (index + 1) * 25 ? '✓' : index + 1 }}</span
                ><strong>{{ step }}</strong
                ><small>{{ activeTask.progress >= (index + 1) * 25 ? '已完成' : '服务端处理中' }}</small>
              </div>
            </div>
            <div class="task-info">
              <div><span>报告类型</span><strong>服务端任务类型</strong></div>
              <div>
                <span>项目范围</span><strong>{{ activeTask.project }}</strong>
              </div>
              <div><span>数据源</span><strong>由报告运行详情返回</strong></div>
              <div><span>报告规模</span><strong>由报告运行详情返回</strong></div>
            </div>
            <div class="task-actions">
              <a-button @click="openReport(activeTask.reportId ?? activeTask.id)">查看报告配置</a-button
              ><a-button type="primary" :loading="isGenerating" @click="generate">{{
                isGenerating ? '生成中...' : '开始生成报告'
              }}</a-button>
            </div>
          </div>
          <div v-else class="empty-report panel">服务端暂无报告任务。</div>
        </template>

        <div v-else-if="tab === '模板管理'" class="record-panel panel">
          <div class="record-head">
            <strong>模板列表</strong><a-button type="primary" @click="selectTab('新建模板')"><PlusOutlined />新建模板</a-button>
          </div>
          <a-alert v-if="generationError" type="error" :message="generationError" show-icon closable @close="generationError = ''" />
          <table>
            <thead>
              <tr>
                <th>模板名称</th>
                <th>类型</th>
                <th>章节</th>
                <th>状态</th>
                <th>更新时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="template in store.templates" :key="template.id">
                <td>
                  <strong>{{ template.name }}</strong>
                </td>
                <td>{{ template.type }}</td>
                <td>{{ template.chapters }}</td>
                <td><StatusTag :value="template.status" /></td>
                <td>{{ template.updatedAt }}</td>
                <td>
                  <RouterLink :to="templateEditorLocation(`/reports/templates/${template.id}/edit`)"
                    ><a-button size="small">编辑</a-button></RouterLink
                  ><a-button size="small" @click="void copyTemplate(template.id)"><CopyOutlined />复制</a-button
                  ><a-button size="small" danger @click="void archiveTemplate(template.id)"><DeleteOutlined />归档</a-button>
                </td>
              </tr>
            </tbody>
          </table>
          <div v-if="!store.templates.length" class="empty-report">服务端暂无报告模板。</div>
        </div>
        <div v-else-if="tab === '报告任务'" class="record-panel panel">
          <div class="record-head">
            <strong>报告任务</strong
            ><a-button :loading="store.loading" @click="store.load(projectStore.currentProject?.id)"><ReloadOutlined />刷新记录</a-button>
          </div>
          <table v-if="reportTaskRows.length">
            <thead>
              <tr>
                <th>任务 ID</th>
                <th>报告名称</th>
                <th>状态</th>
                <th>进度</th>
                <th>创建时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in reportTaskRows" :key="row.id">
                <td>
                  <code>{{ row.id }}</code>
                </td>
                <td>{{ row.name }}</td>
                <td><StatusTag :value="row.status" /></td>
                <td>{{ row.progress }}</td>
                <td>{{ row.createdAt }}</td>
                <td><a-button size="small" @click="openReport(row.reportId ?? row.id)">查看详情</a-button></td>
              </tr>
            </tbody>
          </table>
          <div v-else class="empty-report">服务端暂无进行中或等待处理的报告任务。</div>
        </div>
        <div v-else-if="tab === '生成记录'" class="record-panel panel">
          <div class="record-head">
            <strong>生成记录</strong
            ><a-button :loading="store.loading" @click="store.load(projectStore.currentProject?.id)"><ReloadOutlined />刷新记录</a-button>
          </div>
          <table v-if="generationRows.length">
            <thead>
              <tr>
                <th>生成记录 ID</th>
                <th>报告名称</th>
                <th>最终状态</th>
                <th>完成进度</th>
                <th>生成时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in generationRows" :key="row.id">
                <td>
                  <code>{{ row.id }}</code>
                </td>
                <td>{{ row.name }}</td>
                <td><StatusTag :value="row.status" /></td>
                <td>{{ row.progress }}</td>
                <td>{{ row.createdAt }}</td>
                <td><a-button size="small" @click="openReport(row.reportId ?? row.id)">查看报告</a-button></td>
              </tr>
            </tbody>
          </table>
          <div v-else class="empty-report">服务端暂无历史生成记录。</div>
        </div>
        <div v-else class="record-panel panel">
          <div class="record-head">
            <strong>导出记录</strong
            ><a-button :loading="store.loading" @click="store.load(projectStore.currentProject?.id)"><ReloadOutlined />刷新记录</a-button>
          </div>
          <table v-if="exportRows.length">
            <thead>
              <tr>
                <th>报告名称</th>
                <th>格式</th>
                <th>大小</th>
                <th>状态</th>
                <th>创建时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in exportRows" :key="row.id">
                <td>
                  <strong>{{ row.name }}</strong
                  ><small class="record-subline">{{ row.projectId }} · {{ row.runId }}</small>
                </td>
                <td>{{ row.format.toUpperCase() }}</td>
                <td>{{ row.size }}</td>
                <td><StatusTag :value="row.status === 'healthy' ? '已完成' : row.status" /></td>
                <td>{{ row.createdAt }}</td>
                <td>
                  <a-button size="small" :disabled="row.status !== 'healthy'" @click="downloadExport(row)"
                    ><DownloadOutlined />下载</a-button
                  >
                </td>
              </tr>
            </tbody>
          </table>
          <div v-else class="empty-report">服务端当前没有持久化报告导出 Artifact。</div>
        </div>
      </section>

      <aside v-if="tab === '我的报告'" class="chapter-panel panel">
        <h3>章节生成进度 <small>请打开真实任务详情</small></h3>
        <div class="chapter-progress"><i :style="{ width: `${activeTask?.progress ?? 0}%` }" /></div>
        <div class="empty-report">
          章节明细由报告运行详情返回。<a-button v-if="activeTask" block @click="openReport(activeTask.reportId ?? activeTask.id)"
            >打开任务详情</a-button
          >
        </div>
        <a-button block :loading="store.loading" @click="store.load(projectStore.currentProject?.id)"><ReloadOutlined />刷新进度</a-button>
      </aside>
      <aside v-else class="chapter-panel panel">
        <h3>报告中心概览</h3>
        <div class="report-overview-number">{{ store.templates.length }}</div>
        <p>服务端报告模板数</p>
        <div class="overview-line">
          <span>进行中的生成任务</span><b>{{ store.tasks.filter((task) => task.status === '进行中').length }}</b>
        </div>
        <div class="overview-line">
          <span>报告任务总数</span><b>{{ store.tasks.length }}</b>
        </div>
        <div class="overview-line">
          <span>导出记录</span><b>{{ store.exportTotal }}</b>
        </div>
      </aside>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.reports-page {
  display: grid;
  height: 100%;
  min-height: 0;
  grid-template-columns: minmax(200px, var(--q-sidebar-width)) minmax(0, 1fr) minmax(280px, var(--q-context-width));
  gap: var(--q-space-4);
  padding: var(--q-space-4);
}
.report-sidebar,
.chapter-panel {
  min-height: 0;
  overflow: auto;
  padding: var(--q-space-5) var(--q-space-4);
  box-shadow: none;
}
.report-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0 8px 20px;
  color: var(--q-text-primary);
  font-size: 17px;
}
.report-brand :deep(.anticon) {
  color: var(--q-primary-hover);
  font-size: 22px;
}
.report-sidebar button {
  display: block;
  width: 100%;
  padding: 12px 13px;
  border: 0;
  border-radius: 7px;
  color: var(--q-text-secondary);
  background: transparent;
  text-align: left;
  cursor: pointer;
}
.report-sidebar button:hover,
.report-sidebar button.active {
  color: var(--q-sidebar-item-active-text);
  background: var(--q-sidebar-item-active);
}
.report-storage {
  margin-top: auto;
  padding: 14px 8px 0;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.report-storage strong,
.report-storage span,
.report-storage small {
  display: block;
  margin-bottom: 9px;
}
.report-storage > div {
  height: 6px;
  overflow: hidden;
  border-radius: 5px;
  background: var(--q-progress-track);
}
.report-storage i {
  display: block;
  width: 26%;
  height: 100%;
  background: var(--q-progress-fill);
}
.report-storage small {
  margin-top: 20px;
  color: var(--q-text-subtle);
}
.report-content {
  min-width: 0;
  overflow: auto;
  padding: var(--q-space-5) var(--q-space-2);
}
.template-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: var(--q-space-3);
}
.template-card {
  min-height: 185px;
  padding: 15px;
  border: 1px solid var(--q-border);
  text-align: left;
  cursor: pointer;
}
.template-card:hover,
.template-card.selected {
  border-color: var(--q-card-selected-border);
}
.template-icon {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  float: left;
  margin-right: 9px;
  border-radius: 8px;
  font-size: 20px;
}
.template-card :deep(.status-tag) {
  float: right;
}
.template-card h3 {
  clear: both;
  margin: 18px 0 6px;
  color: var(--q-text-primary);
  font-size: 13px;
}
.template-card p {
  height: 35px;
  margin: 0;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
  line-height: 1.6;
}
.template-card footer {
  margin-top: 18px;
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.new-template {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  border-style: dashed;
  color: var(--q-primary-hover);
  text-align: center;
}
.new-template strong {
  color: var(--q-text-body);
  font-size: 13px;
}
.new-template small {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.report-task {
  margin-top: 12px;
  padding: 16px;
  box-shadow: none;
}
.task-head,
.task-document {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.task-document > span {
  display: grid;
  width: 50px;
  height: 58px;
  place-items: center;
  border-radius: 6px;
  color: var(--q-text-body);
  background: var(--q-error-bg);
  font-size: 27px;
}
.task-document h2 {
  margin: 0 0 6px;
  color: var(--q-text-primary);
  font-size: 15px;
}
.task-document p {
  margin: 0;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.progress-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 18px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.progress-bar,
.chapter-progress {
  flex: 1;
  height: 7px;
  overflow: hidden;
  border-radius: 5px;
  background: var(--q-progress-track);
}
.progress-bar i,
.chapter-progress i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--q-progress-fill);
}
.progress-row strong {
  color: var(--q-text-primary);
}
.steps {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  margin: 24px 0 20px;
}
.report-step {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 7px;
  color: var(--q-text-secondary);
}
.report-step::after {
  position: absolute;
  top: 14px;
  right: -50%;
  width: 100%;
  border-top: 1px dashed var(--q-border-strong);
  content: '';
}
.report-step:last-child::after {
  display: none;
}
.report-step span {
  z-index: 1;
  display: grid;
  width: 29px;
  height: 29px;
  place-items: center;
  border: 1px solid var(--q-border-strong);
  border-radius: 50%;
  background: var(--q-bg-surface);
}
.report-step.done span {
  border-color: var(--q-success);
  color: var(--q-success);
}
.report-step.active span {
  border-color: var(--q-primary);
  color: var(--q-text-on-primary);
  background: var(--q-primary);
}
.report-step strong {
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
.report-step small {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.task-info {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px;
  padding: 13px;
  border: 1px solid var(--q-border);
  border-radius: 6px;
}
.task-info div {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.task-info strong {
  color: var(--q-text-primary);
  font-weight: 400;
}
.task-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 14px;
}
.chapter-panel h3 {
  display: flex;
  justify-content: space-between;
  margin: 5px 0 14px;
  color: var(--q-text-primary);
  font-size: 14px;
}
.chapter-panel h3 small {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
  font-weight: 400;
}
.chapter-progress {
  margin-bottom: 14px;
}
.chapter-panel ol {
  margin: 0 0 15px;
  padding: 0;
  list-style: none;
}
.chapter-panel li {
  display: grid;
  grid-template-columns: 25px minmax(0, 1fr) auto 34px;
  align-items: center;
  gap: 5px;
  padding: 10px 3px;
  border-bottom: 1px solid var(--q-border);
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
.chapter-panel li > span {
  display: grid;
  place-items: center;
  color: var(--q-text-secondary);
}
.chapter-panel li strong {
  overflow: hidden;
  font-weight: 400;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chapter-panel li > b {
  color: var(--q-text-body);
  font-weight: 400;
  text-align: right;
}
.record-panel {
  min-height: 330px;
  padding: 15px;
  box-shadow: none;
}
.record-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
  color: var(--q-text-primary);
}
.record-panel table {
  width: 100%;
  border-collapse: collapse;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
.record-panel th,
.record-panel td {
  padding: 13px 8px;
  border-bottom: 1px solid var(--q-border);
  text-align: left;
}
.record-panel th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
}
.record-panel code {
  color: var(--q-code-text);
}
.record-panel td strong {
  color: var(--q-text-primary);
  font-weight: 500;
}
.record-panel td .ant-btn {
  margin-right: 4px;
}
.report-overview-number {
  margin-top: 32px;
  color: var(--q-primary-hover);
  font-size: 42px;
  font-weight: 700;
}
.chapter-panel p {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.overview-line {
  display: flex;
  justify-content: space-between;
  padding: 14px 0;
  border-bottom: 1px solid var(--q-border);
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.overview-line b {
  color: var(--q-text-primary);
  font-weight: 500;
}
@media (max-width: 1280px) {
  .reports-page {
    grid-template-columns: 185px minmax(0, 1fr) 250px;
  }
  .template-grid {
    grid-template-columns: repeat(2, minmax(160px, 1fr));
  }
}
@media (max-width: 1050px) {
  .reports-page {
    grid-template-columns: 175px minmax(0, 1fr);
  }
  .chapter-panel {
    display: none;
  }
  .template-grid {
    grid-template-columns: repeat(2, minmax(150px, 1fr));
  }
}
.report-storage i {
  width: 0;
}
.empty-report {
  display: grid;
  min-height: 180px;
  place-items: center;
  padding: 22px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
  text-align: center;
}
.empty-report .ant-btn {
  margin-top: 12px;
}

/* Theme/layout normalization: shared surfaces and readable report density. */
.reports-page {
  grid-template-columns: 208px minmax(0, 1fr) var(--q-context-width);
  gap: 16px;
  padding: 16px;
}
.report-sidebar,
.chapter-panel {
  border: 1px solid var(--q-border);
  border-radius: var(--q-radius);
  background: var(--q-bg-surface);
}
.report-sidebar {
  display: flex;
  flex-direction: column;
}
.report-brand {
  color: var(--q-text-primary);
}
.report-brand :deep(.anticon) {
  color: var(--q-primary-hover);
}
.report-sidebar button {
  color: var(--q-text-secondary);
}
.report-sidebar button:hover {
  color: var(--q-text-primary);
  background: var(--q-sidebar-item-hover);
}
.report-sidebar button.active {
  color: var(--q-sidebar-item-active-text);
  background: var(--q-sidebar-item-active);
}
.report-storage {
  margin-top: auto;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.report-storage > div {
  background: var(--q-progress-track);
}
.report-storage i {
  background: var(--q-progress-fill);
}
.report-storage small {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.report-content {
  padding: 16px 8px 24px;
}
.template-grid {
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}
.template-card {
  min-width: 0;
  min-height: 198px;
  background: var(--q-bg-surface);
}
.template-card:hover,
.template-card.selected {
  border-color: var(--q-card-selected-border);
  background: var(--q-card-selected-bg);
}
.template-card h3 {
  color: var(--q-text-primary);
  font-size: 15px;
}
.template-card p {
  color: var(--q-text-body);
  font-size: var(--q-body-size);
}
.template-card footer {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.new-template,
.new-template strong {
  color: var(--q-primary-hover);
}
.new-template small {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.report-task,
.record-panel {
  border: 1px solid var(--q-border);
  border-radius: var(--q-radius);
  background: var(--q-bg-surface);
}
.task-document > span {
  color: var(--q-error);
  background: var(--q-error-bg);
}
.task-document h2,
.record-head,
.chapter-panel h3 {
  color: var(--q-text-primary);
}
.task-document p,
.chapter-panel p {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.progress-row,
.task-info div,
.report-step {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.progress-bar,
.chapter-progress {
  background: var(--q-progress-track);
}
.progress-bar i,
.chapter-progress i {
  background: var(--q-progress-fill);
}
.progress-row strong {
  color: var(--q-text-primary);
}
.report-step::after {
  border-top-color: var(--q-border-strong);
}
.report-step span {
  border-color: var(--q-border-strong);
  background: var(--q-bg-surface-raised);
}
.report-step.active span {
  border-color: var(--q-primary);
  color: var(--q-text-on-primary);
  background: var(--q-primary);
}
.report-step strong {
  color: var(--q-text-primary);
  font-size: var(--q-meta-size);
}
.report-step small,
.chapter-panel h3 small {
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.task-info {
  background: var(--q-bg-surface-soft);
}
.task-info strong {
  color: var(--q-text-primary);
  font-size: var(--q-body-size);
}
.chapter-panel li {
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
.chapter-panel li > span,
.chapter-panel li > b {
  color: var(--q-text-secondary);
}
.record-panel table {
  color: var(--q-text-body);
  font-size: var(--q-body-size);
}
.record-panel th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
}
.record-panel td strong {
  color: var(--q-text-primary);
}
.record-panel code {
  color: var(--q-code-text);
}
.report-overview-number {
  color: var(--q-primary-hover);
}
.overview-line {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.overview-line b {
  color: var(--q-text-primary);
}
.empty-report {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
@media (max-width: 1280px) {
  .reports-page {
    grid-template-columns: 192px minmax(0, 1fr) 240px;
  }
  .template-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 1050px) {
  .reports-page {
    grid-template-columns: 192px minmax(0, 1fr);
  }
}
@media (max-width: 760px) {
  .reports-page {
    display: block;
    padding: 12px;
  }
  .report-sidebar {
    max-height: none;
    margin-bottom: 12px;
  }
  .report-content {
    padding: 8px 0 20px;
  }
  .template-grid {
    grid-template-columns: 1fr;
  }
  .task-head,
  .task-document {
    align-items: flex-start;
    flex-direction: column;
  }
  .task-document p {
    overflow-wrap: anywhere;
  }
}

@media (max-width: 1280px) {
  .reports-page {
    grid-template-columns: 200px minmax(0, 1fr) 280px;
  }
}
@media (max-width: 1050px) {
  .reports-page {
    grid-template-columns: 200px minmax(0, 1fr);
  }

  .chapter-panel {
    display: none;
  }
}
@media (max-width: 760px) {
  .reports-page {
    display: block;
    padding: 12px;
  }

  .report-content {
    padding: 8px 0 20px;
  }

  .template-grid {
    grid-template-columns: 1fr;
  }
}
</style>
