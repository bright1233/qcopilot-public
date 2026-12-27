<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowLeftOutlined, ReloadOutlined, PauseOutlined, PlayCircleOutlined, StopOutlined } from '@ant-design/icons-vue'
import { useRoute, useRouter } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useWorkflowStore } from '@/stores/workflow'
import { cancelWorkflowRun, getWorkflowRunEvents, pauseWorkflowRun, resumeWorkflowRun } from '@/services/workflow.service'
import { useProjectStore } from '@/stores/project'

const route = useRoute()
const router = useRouter()
const store = useWorkflowStore()
const projectStore = useProjectStore()
const workflow = computed(() => store.workflows.find((item) => item.id === route.params.workflowId))
const statusFilter = ref('全部状态')
const logs = ref<string[]>([])
const loadingLogs = ref(false)
const actionRunId = ref('')
const errorMessage = ref('')
const normalizeReturnPath = (value: unknown): string | null => {
  const path = Array.isArray(value) ? value[0] : value
  if (typeof path !== 'string') return null
  const pathname = path.split(/[?#]/u)[0]
  if (pathname === '/workflows' || /^\/workflows\/[^/]+\/executions$/u.test(pathname)) return path
  return null
}
const returnPath = computed(
  () =>
    normalizeReturnPath(route.query.returnTo) ??
    normalizeReturnPath(typeof window === 'undefined' ? null : window.history.state?.back) ??
    '/workflows',
)
const returnLabel = computed(() => (returnPath.value.includes('/executions') ? '执行记录' : '工作流管理'))
const editorLocation = computed(() => ({
  path: `/workflows/${String(route.params.workflowId)}/edit`,
  query: { returnTo: route.fullPath },
}))
const executions = computed(() =>
  store.executions.filter(
    (item) => item.workflowId === route.params.workflowId && (statusFilter.value === '全部状态' || item.status === statusFilter.value),
  ),
)
const allExecutions = computed(() => store.executions.filter((item) => item.workflowId === route.params.workflowId))
const successRate = computed(() =>
  allExecutions.value.length
    ? `${Math.round((allExecutions.value.filter((item) => item.status === '成功').length / allExecutions.value.length) * 1000) / 10}%`
    : '—',
)
const latestExecution = computed(() => allExecutions.value[0])
const averageDuration = computed(() => {
  const values = allExecutions.value
    .map((item) => Number.parseFloat(item.duration.replace('s', '')))
    .filter((value) => Number.isFinite(value))
  return values.length ? `${(values.reduce((sum, value) => sum + value, 0) / values.length).toFixed(1)}s` : '—'
})
const refresh = async (): Promise<void> => {
  try {
    if (!projectStore.loaded) await projectStore.loadProjects()
    const projectId = projectStore.currentProject?.id
    if (!projectId) throw new Error('未选择当前项目')
    await store.load(projectId)
    errorMessage.value = ''
  } catch (error: unknown) {
    errorMessage.value = error instanceof Error ? error.message : '执行记录加载失败'
  }
}
const viewLogs = async (runId: string): Promise<void> => {
  loadingLogs.value = true
  try {
    const events = await getWorkflowRunEvents(runId)
    logs.value = events.map((event) => `${event.created_at?.replace('T', ' ').slice(0, 19) ?? '服务端事件'}　${event.event_type}`)
    if (!logs.value.length) logs.value = ['该执行暂无事件记录']
  } catch (error: unknown) {
    logs.value = [error instanceof Error ? error.message : '日志加载失败']
  } finally {
    loadingLogs.value = false
  }
}
const runAction = async (runId: string, action: 'pause' | 'resume' | 'cancel'): Promise<void> => {
  actionRunId.value = `${action}:${runId}`
  errorMessage.value = ''
  try {
    if (action === 'pause') await pauseWorkflowRun(runId)
    else if (action === 'resume') await resumeWorkflowRun(runId)
    else await cancelWorkflowRun(runId)
    await refresh()
  } catch (error: unknown) {
    errorMessage.value = error instanceof Error ? error.message : '工作流运行控制失败'
  } finally {
    actionRunId.value = ''
  }
}
onMounted(() => {
  void refresh()
})
watch(
  () => projectStore.currentProject?.id,
  (projectId, previousProjectId) => {
    if (projectId && projectId !== previousProjectId) void refresh()
  },
)
const goBack = (): void => {
  const historyReturnPath = normalizeReturnPath(typeof window === 'undefined' ? null : window.history.state?.back)
  if (historyReturnPath === returnPath.value) {
    router.back()
    return
  }
  void router.push(returnPath.value)
}
</script>

<template>
  <AppLayout
    ><div class="execution-page">
      <PageHeader
        eyebrow="WORKFLOW EXECUTIONS / 04"
        :title="`${workflow?.name ?? '工作流'} · 执行记录`"
        description="查看节点级执行状态、耗时和输出结果。"
        ><a-button @click="goBack"><ArrowLeftOutlined />{{ returnLabel }}</a-button
        ><a-button @click="router.push(editorLocation)">返回编辑器</a-button
        ><a-button type="primary" :loading="store.loaded === false" @click="refresh"><ReloadOutlined />刷新状态</a-button></PageHeader
      ><a-alert v-if="errorMessage" type="error" :message="errorMessage" show-icon />
      <div class="execution-summary">
        <div class="summary-card panel">
          <span>总执行次数</span><strong>{{ allExecutions.length }}</strong
          ><small>来自服务端记录</small>
        </div>
        <div class="summary-card panel">
          <span>成功率</span><strong>{{ successRate }}</strong
          ><small>按当前工作流计算</small>
        </div>
        <div class="summary-card panel">
          <span>平均耗时</span><strong>{{ averageDuration }}</strong
          ><small>根据已返回 duration_ms 的真实记录计算</small>
        </div>
        <div class="summary-card panel">
          <span>当前状态</span><StatusTag :value="workflow?.status ?? '草稿'" /><small
            >最近一次：{{ latestExecution?.startedAt ?? '暂无记录' }}</small
          >
        </div>
      </div>
      <div class="execution-detail panel">
        <div class="detail-head">
          <div>
            <h2>执行记录</h2>
            <p>{{ workflow?.description }}</p>
          </div>
          <a-select
            v-model:value="statusFilter"
            :options="['全部状态', '成功', '运行中', '暂停', '等待中', '失败', '已超时'].map((value) => ({ label: value, value }))"
          />
        </div>
        <table>
          <thead>
            <tr>
              <th>执行 ID</th>
              <th>状态</th>
              <th>开始时间</th>
              <th>耗时</th>
              <th>节点进度</th>
              <th>输出结果</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="execution in executions" :key="execution.id">
              <td>
                <code>{{ execution.id }}</code>
              </td>
              <td><StatusTag :value="execution.status" /></td>
              <td>{{ execution.startedAt }}</td>
              <td>{{ execution.duration }}</td>
              <td>
                <div class="node-progress"><i :style="{ width: `${execution.progress ?? 0}%` }" /></div>
                <small>{{ Math.round(execution.progress ?? 0) }}%</small>
              </td>
              <td>
                <span v-if="execution.hasOutput" class="output-ready">已生成 Artifact</span
                ><span v-else class="output-pending">暂无 Artifact</span>
              </td>
              <td>
                <a-button size="small" :loading="loadingLogs" @click="viewLogs(execution.id)">查看日志</a-button>
                <a-button
                  v-if="execution.status === '运行中'"
                  size="small"
                  :loading="actionRunId === `pause:${execution.id}`"
                  @click="void runAction(execution.id, 'pause')"
                  ><PauseOutlined />暂停</a-button
                >
                <a-button
                  v-if="execution.status === '暂停' || execution.status === '等待中'"
                  size="small"
                  :loading="actionRunId === `resume:${execution.id}`"
                  @click="void runAction(execution.id, 'resume')"
                  ><PlayCircleOutlined />恢复</a-button
                >
                <a-button
                  v-if="!['成功', '失败', '已超时'].includes(execution.status)"
                  size="small"
                  danger
                  :loading="actionRunId === `cancel:${execution.id}`"
                  @click="void runAction(execution.id, 'cancel')"
                  ><StopOutlined />取消</a-button
                >
              </td>
            </tr>
          </tbody>
        </table>
        <div v-if="executions.length === 0" class="empty-executions">当前筛选条件暂无执行记录。</div>
      </div>
      <div class="log-panel panel">
        <h3>执行事件</h3>
        <div v-for="log in logs" :key="log"><span class="log-dot" />{{ log }}</div>
        <div v-if="logs.length === 0">选择执行记录查看服务端事件。</div>
      </div>
    </div></AppLayout
  >
</template>

<style scoped lang="scss">
.execution-page {
  height: 100%;
  max-width: 1680px;
  margin: 0 auto;
  overflow: auto;
  padding: 24px clamp(20px, 4vw, 48px) 48px;
}
.execution-summary {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
  max-width: 1380px;
  margin: 0 auto 14px;
}
.summary-card {
  display: flex;
  min-height: 105px;
  flex-direction: column;
  gap: 6px;
  padding: 17px;
  box-shadow: none;
}
.summary-card span,
.summary-card small {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.summary-card strong {
  color: var(--q-text-primary);
  font-size: 24px;
}
.execution-detail,
.log-panel {
  max-width: 1380px;
  margin: 0 auto 14px;
  padding: 15px;
  box-shadow: none;
}
.execution-detail,
.log-panel {
  overflow-x: auto;
}
.detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: 15px;
}
.detail-head h2 {
  margin: 0 0 6px;
  color: var(--q-text-primary);
  font-size: 16px;
}
.detail-head p {
  margin: 0;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.detail-head .ant-select {
  width: 130px;
}
table {
  width: 100%;
  border-collapse: collapse;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
th,
td {
  padding: 13px 9px;
  border-bottom: 1px solid var(--q-border);
  text-align: left;
}
th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
  font-weight: 500;
}
code {
  color: var(--q-code-text);
}
tbody tr:hover {
  background: var(--q-table-row-hover);
}
.node-progress {
  width: 90px;
  height: 6px;
  overflow: hidden;
  border-radius: 4px;
  background: var(--q-progress-track);
}
.node-progress i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--q-progress-fill);
}
.output-ready {
  color: var(--q-success);
}
.output-pending {
  color: var(--q-text-secondary);
}
.log-panel h3 {
  margin: 0 0 13px;
  color: var(--q-text-primary);
  font-size: 14px;
}
.log-panel div {
  padding: 8px 0;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.log-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  margin-right: 8px;
  border-radius: 50%;
  background: var(--q-primary);
}
@media (max-width: 760px) {
  .execution-page {
    padding: 16px 12px 32px;
  }

  .execution-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .detail-head {
    align-items: stretch;
    flex-direction: column;
  }
}
</style>
