<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ReloadOutlined, SearchOutlined, ApartmentOutlined, PlusOutlined } from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useProjectStore } from '@/stores/project'
import { createMission, listMissions, type MissionPlanPayload } from '@/services/mission.service'

interface LatestRun {
  id: string
  status: string
  task_id?: string | null
  current_step_id?: string | null
  updated_at?: string
  error_code?: string | null
}

interface MissionListItem {
  id: string
  project_id: string
  title: string
  goal: string
  status: string
  current_version: number
  created_at: string
  updated_at: string
  latest_run?: LatestRun | null
}

const router = useRouter()
const projectStore = useProjectStore()
const items = ref<MissionListItem[]>([])
const search = ref('')
const status = ref('全部状态')
const loading = ref(false)
const error = ref('')
const createOpen = ref(false)
const createSaving = ref(false)
const createForm = ref({ title: '', goal: '' })
const statuses = ['全部状态', 'draft', 'running', 'paused', 'waiting_user', 'waiting_dependency', 'completed', 'failed', 'cancelled']
const statusLabels: Record<string, string> = {
  draft: '草稿',
  planning: '规划中',
  queued: '排队中',
  running: '运行中',
  paused: '已暂停',
  waiting_user: '等待用户',
  waiting_dependency: '等待依赖',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
}
const label = (value: string): string => statusLabels[value] ?? value
const projectId = computed(() => projectStore.currentProject?.id ?? '')
const filtered = computed(() =>
  items.value.filter((item) => {
    const matchesSearch = !search.value.trim() || `${item.title} ${item.goal}`.toLowerCase().includes(search.value.trim().toLowerCase())
    const currentStatus = item.latest_run?.status ?? item.status
    return matchesSearch && (status.value === '全部状态' || currentStatus === status.value)
  }),
)
const counts = computed(() => ({
  total: items.value.length,
  running: items.value.filter((item) => ['running', 'queued', 'planning'].includes(item.latest_run?.status ?? item.status)).length,
  waiting: items.value.filter((item) => ['waiting_user', 'waiting_dependency', 'paused'].includes(item.latest_run?.status ?? item.status))
    .length,
  completed: items.value.filter((item) => (item.latest_run?.status ?? item.status) === 'completed').length,
}))

const refresh = async (): Promise<void> => {
  if (!projectId.value) {
    error.value = '请先选择项目，再查看 Mission。'
    items.value = []
    return
  }
  loading.value = true
  error.value = ''
  try {
    items.value = (await listMissions(projectId.value)).items as unknown as MissionListItem[]
  } catch (reason: unknown) {
    error.value = reason instanceof Error ? reason.message : 'Mission 列表加载失败'
    items.value = []
  } finally {
    loading.value = false
  }
}

const openMission = (item: MissionListItem): void => {
  const runId = item.latest_run?.id
  router.push(runId ? `/missions/${item.id}?run_id=${encodeURIComponent(runId)}` : `/missions/${item.id}`)
}

const openCreate = (): void => {
  createForm.value = { title: '', goal: '' }
  createOpen.value = true
}

const submitCreate = async (): Promise<void> => {
  const title = createForm.value.title.trim()
  const goal = createForm.value.goal.trim()
  if (!projectId.value || !title || !goal) {
    error.value = '请填写 Mission 名称和目标，并确认当前项目已选择。'
    return
  }
  createSaving.value = true
  error.value = ''
  const plan: MissionPlanPayload = {
    mission_goal: goal,
    project_id: projectId.value,
    steps: [
      {
        step_id: 'data_evidence',
        step_type: 'data',
        agent_id: 'data_agent',
        goal: `通过 data.query 获取：${goal}`,
        allowed_tools: ['data.query'],
        output_contract: { type: 'DataEvidence' },
        evidence_policy: { required_refs: ['data_query'] },
        budget: { max_tool_calls: 1 },
      },
    ],
    budget: { max_tool_calls: 1, max_duration_seconds: 300 },
    metadata: { created_from: 'mission_center' },
  }
  try {
    const result = await createMission(plan, title)
    createOpen.value = false
    await router.push(`/missions/${result.mission_id}?run_id=${encodeURIComponent(result.run_id)}`)
  } catch (reason: unknown) {
    error.value = reason instanceof Error ? reason.message : 'Mission 创建失败'
  } finally {
    createSaving.value = false
  }
}

onMounted(async () => {
  if (!projectStore.loaded) {
    try {
      await projectStore.loadProjects()
    } catch {
      /* page shows project error */
    }
  }
  await refresh()
})
watch(projectId, () => {
  void refresh()
})
</script>

<template>
  <AppLayout>
    <div class="missions-page">
      <PageHeader
        eyebrow="MISSION ORCHESTRATION / 08"
        title="Mission 编排"
        description="查看跨数据、知识、GIS、MCP 与报告能力的受控协同任务。所有状态、运行记录和项目范围来自服务端。"
      >
        <a-button :loading="loading" @click="refresh"><ReloadOutlined />刷新</a-button
        ><a-button type="primary" @click="openCreate"><PlusOutlined />新建 Mission</a-button>
      </PageHeader>
      <a-alert v-if="error" type="error" :message="error" show-icon />
      <div class="mission-summary">
        <div class="summary-card panel">
          <span>当前项目 Mission</span><strong>{{ counts.total }}</strong
          ><small>项目：{{ projectStore.currentProject?.name ?? '未选择' }}</small>
        </div>
        <div class="summary-card panel">
          <span>运行中</span><strong>{{ counts.running }}</strong
          ><small>queued / planning / running</small>
        </div>
        <div class="summary-card panel">
          <span>等待处理</span><strong>{{ counts.waiting }}</strong
          ><small>需要依赖、用户或恢复</small>
        </div>
        <div class="summary-card panel">
          <span>已完成</span><strong>{{ counts.completed }}</strong
          ><small>以最近一次运行状态统计</small>
        </div>
      </div>
      <div class="mission-toolbar panel">
        <a-input v-model:value="search" placeholder="搜索 Mission 目标或标题"
          ><template #prefix><SearchOutlined /></template></a-input
        ><a-select
          v-model:value="status"
          :options="statuses.map((value) => ({ label: value === '全部状态' ? value : label(value), value }))"
        />
      </div>
      <div v-if="loading && !items.length" class="empty-state panel">正在读取服务端 Mission…</div>
      <div v-else-if="!filtered.length" class="empty-state panel">
        当前项目暂无匹配的 Mission。新建 Mission 后，它会在这里显示真实计划和运行状态。
      </div>
      <div v-else class="mission-table panel">
        <table>
          <thead>
            <tr>
              <th>Mission</th>
              <th>目标</th>
              <th>状态</th>
              <th>最近运行</th>
              <th>版本</th>
              <th>更新时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in filtered" :key="item.id">
              <td>
                <div class="mission-name">
                  <span class="mission-icon"><ApartmentOutlined /></span>
                  <div>
                    <strong>{{ item.title || item.id }}</strong
                    ><code>{{ item.id }}</code>
                  </div>
                </div>
              </td>
              <td class="goal-cell">{{ item.goal }}</td>
              <td><StatusTag :value="label(item.latest_run?.status ?? item.status)" /></td>
              <td>
                <template v-if="item.latest_run"
                  ><code>{{ item.latest_run.id }}</code
                  ><small>{{ label(item.latest_run.status) }}</small></template
                ><span v-else class="muted">尚无运行</span>
              </td>
              <td>v{{ item.current_version }}</td>
              <td>{{ item.updated_at }}</td>
              <td><a-button size="small" @click="openMission(item)">查看详情</a-button></td>
            </tr>
          </tbody>
        </table>
      </div>
      <a-modal
        v-model:open="createOpen"
        title="新建 Mission"
        ok-text="创建计划"
        cancel-text="取消"
        :confirm-loading="createSaving"
        @ok="submitCreate"
      >
        <a-alert
          type="info"
          show-icon
          message="创建后可在详情页启动真实 data.query 任务"
          description="系统只保存受控计划，不会编造数据；执行结果、证据和失败状态由服务端返回。"
          class="create-tip"
        />
        <a-form layout="vertical">
          <a-form-item label="Mission 名称" required
            ><a-input v-model:value="createForm.title" maxlength="255" placeholder="例如：洪雅隐患点统计"
          /></a-form-item>
          <a-form-item label="任务目标" required
            ><a-textarea v-model:value="createForm.goal" :rows="4" maxlength="4000" show-count placeholder="描述需要查询或分析的真实目标"
          /></a-form-item>
        </a-form>
      </a-modal>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.missions-page {
  height: 100%;
  overflow: auto;
  padding: 31px 5vw 48px;
}
.mission-summary {
  display: grid;
  max-width: 1380px;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin: 0 auto 15px;
}
.summary-card {
  padding: 16px;
}
.summary-card span,
.summary-card small {
  display: block;
  color: #8aa7c4;
  font-size: 11px;
}
.summary-card strong {
  display: block;
  margin: 10px 0 4px;
  color: #edf5ff;
  font-size: 25px;
}
.mission-toolbar {
  display: flex;
  max-width: 1380px;
  gap: 10px;
  margin: 0 auto 15px;
  padding: 12px;
}
.mission-toolbar .ant-input {
  max-width: 460px;
}
.mission-toolbar .ant-select {
  width: 160px;
}
.mission-table {
  max-width: 1380px;
  margin: 0 auto;
  overflow: auto;
  padding: 0 14px;
}
.mission-table table {
  width: 100%;
  border-collapse: collapse;
  color: #b8cce0;
  font-size: 12px;
}
.mission-table th,
.mission-table td {
  padding: 14px 10px;
  border-bottom: 1px solid var(--q-border);
  text-align: left;
  vertical-align: middle;
}
.mission-table th {
  color: #e4effa;
  background: rgba(18, 57, 95, 0.5);
}
.mission-name {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 180px;
}
.mission-name strong,
.mission-name code,
.mission-table td small {
  display: block;
}
.mission-name strong {
  color: #e8f3ff;
}
.mission-name code,
.mission-table td small {
  margin-top: 4px;
  color: #7899b8;
  font-size: 10px;
}
.mission-icon {
  display: grid;
  width: 32px;
  height: 32px;
  place-items: center;
  border-radius: 8px;
  color: #65b8ff;
  background: rgba(47, 128, 237, 0.18);
}
.goal-cell {
  max-width: 390px;
  color: #9eb8d0;
}
.muted {
  color: #7894ad;
}
.empty-state {
  max-width: 1380px;
  margin: 0 auto;
  padding: 52px 20px;
  color: #89a6c1;
  text-align: center;
}
.create-tip {
  margin-bottom: 16px;
}
@media (max-width: 1000px) {
  .mission-summary {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
