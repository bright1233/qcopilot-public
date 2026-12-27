<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeftOutlined, ReloadOutlined, PauseOutlined, PlayCircleOutlined, StopOutlined } from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useProjectStore } from '@/stores/project'
import {
  getMissionRun,
  listMissions,
  pauseMission,
  resumeMission,
  cancelMission,
  retryMission,
  startMission,
  listMissionAudit,
  getMissionEvidence,
  type MissionEvidencePanelData,
  streamMissionEvents,
  type MissionAuditEvent,
  type MissionEvent,
} from '@/services/mission.service'

interface StepSnapshot {
  id: string
  step_id: string
  status: string
  attempt: number
  output?: Record<string, unknown>
  error_code?: string | null
  allowed_tools?: string[]
  step_type?: string
  agent_id?: string
  goal?: string
}
interface MissionSnapshot {
  mission: { id: string; project_id: string; goal: string; status: string; metadata?: Record<string, unknown> }
  run: {
    id: string
    mission_id: string
    status: string
    plan_version: number
    task_id?: string | null
    current_step_id?: string | null
    cancel_requested?: boolean
    error_code?: string | null
    error_message?: string | null
  }
  steps: Record<string, StepSnapshot>
}

const route = useRoute()
const router = useRouter()
const projectStore = useProjectStore()
const snapshot = ref<MissionSnapshot | null>(null)
const events = ref<MissionEvent[]>([])
const auditEvents = ref<MissionAuditEvent[]>([])
const evidencePanel = ref<MissionEvidencePanelData | null>(null)
const loading = ref(false)
const action = ref('')
const error = ref('')
let timer: number | undefined
let eventRunId = ''
let eventAbortController: AbortController | undefined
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
  pending: '待处理',
  ready: '就绪',
}
const label = (value: string): string => statusLabels[value] ?? value
const missionId = computed(() => String(route.params.missionId ?? ''))
const scopeProjectId = computed(() => snapshot.value?.mission.project_id ?? projectStore.currentProject?.id ?? '')
const runStatus = computed(() => snapshot.value?.run.status ?? snapshot.value?.mission.status ?? 'unknown')
const stepEntries = computed(() => Object.entries(snapshot.value?.steps ?? {}))
const canStart = computed(() =>
  Boolean(snapshot.value?.run && !snapshot.value.run.task_id && !['completed', 'cancelled'].includes(runStatus.value)),
)
const canPause = computed(() => ['queued', 'running', 'waiting_user', 'waiting_dependency'].includes(runStatus.value))
const canResume = computed(() => ['paused', 'failed', 'waiting_dependency', 'waiting_user'].includes(runStatus.value))
const canCancel = computed(() => !['completed', 'cancelled'].includes(runStatus.value))
const canRetry = computed(
  () =>
    ['failed'].includes(runStatus.value) &&
    stepEntries.value.some(([, step]) => step.status === 'failed' && step.error_code !== 'MISSION_UNKNOWN_OUTCOME'),
)

const startEventStream = (runId: string): void => {
  if (eventRunId === runId) return
  eventAbortController?.abort()
  eventAbortController = new AbortController()
  eventRunId = runId
  events.value = []
  void streamMissionEvents(
    runId,
    scopeProjectId.value,
    (event) => {
      if (!events.value.some((item) => item.sequence === event.sequence)) events.value.push(event)
    },
    eventAbortController.signal,
  ).catch((reason: unknown) => {
    if (!(reason instanceof DOMException && reason.name === 'AbortError'))
      error.value = reason instanceof Error ? reason.message : 'Mission SSE 连接失败'
  })
}

const load = async (): Promise<void> => {
  loading.value = true
  error.value = ''
  try {
    let runId = String(route.query.run_id ?? '')
    if (!runId && route.params.runId) runId = String(route.params.runId)
    if (!runId && missionId.value) {
      const projectId = projectStore.currentProject?.id
      if (!projectId) throw new Error('请先选择项目')
      const list = await listMissions(projectId)
      const item = (list.items as Array<Record<string, unknown>>).find((candidate) => candidate.id === missionId.value)
      const latest = item?.latest_run as { id?: string } | null | undefined
      runId = latest?.id ?? ''
    }
    if (!runId) {
      snapshot.value = null
      return
    }
    if (!scopeProjectId.value) throw new Error('缺少项目上下文，无法读取 Mission 运行')
    snapshot.value = (await getMissionRun(runId, scopeProjectId.value)) as unknown as MissionSnapshot
    auditEvents.value = await listMissionAudit(runId, scopeProjectId.value)
    evidencePanel.value = await getMissionEvidence(runId, scopeProjectId.value)
    startEventStream(runId)
  } catch (reason: unknown) {
    error.value = reason instanceof Error ? reason.message : 'Mission 运行详情加载失败'
  } finally {
    loading.value = false
  }
}

const startRequest = (): Parameters<typeof startMission>[1] => {
  const callsByStep: Parameters<typeof startMission>[1]['calls_by_step'] = {}
  const allowed = new Set<string>()
  for (const [stepKey, step] of stepEntries.value) {
    const toolId = step.allowed_tools?.find((item) => ['data.query', 'rag.search', 'workflow.search'].includes(item))
    if (!toolId) continue
    allowed.add(toolId)
    callsByStep[stepKey] = [
      {
        tool_id: toolId,
        params: toolId === 'rag.search' ? { query: snapshot.value?.mission.goal ?? '' } : { message: snapshot.value?.mission.goal ?? '' },
      },
    ]
  }
  return {
    calls_by_step: callsByStep,
    context: { project_id: scopeProjectId.value, task_id: `mission_task_${Date.now()}` },
    permission_snapshot: { project_id: scopeProjectId.value, allowed_tool_ids: [...allowed] },
    input_refs_by_step: {},
  }
}

const runAction = async (name: 'start' | 'pause' | 'resume' | 'cancel' | 'retry'): Promise<void> => {
  const runId = snapshot.value?.run.id
  if (!runId) return
  action.value = name
  error.value = ''
  try {
    if (!scopeProjectId.value) throw new Error('缺少项目上下文，无法操作 Mission')
    if (name === 'start') {
      await startMission(runId, startRequest())
      await load()
      return
    }
    snapshot.value = (name === 'pause'
      ? await pauseMission(runId, scopeProjectId.value)
      : name === 'resume'
        ? await resumeMission(runId, scopeProjectId.value)
        : name === 'cancel'
          ? await cancelMission(runId, scopeProjectId.value)
          : await retryMission(runId, scopeProjectId.value)) as unknown as MissionSnapshot
    auditEvents.value = await listMissionAudit(runId, scopeProjectId.value)
  } catch (reason: unknown) {
    error.value = reason instanceof Error ? reason.message : 'Mission 操作失败'
  } finally {
    action.value = ''
  }
}

onMounted(async () => {
  await load()
  timer = window.setInterval(() => {
    if (['queued', 'running', 'planning'].includes(runStatus.value)) void load()
  }, 5000)
})
onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
  eventAbortController?.abort()
})
</script>

<template>
  <AppLayout>
    <div class="mission-detail-page">
      <PageHeader
        eyebrow="MISSION RUN / 08"
        :title="snapshot?.mission.goal ?? missionId"
        description="查看持久化 Mission 运行、节点状态、错误原因和恢复控制。运行状态来自 PostgreSQL/Celery，不使用前端占位数据。"
      >
        <a-button @click="router.push('/missions')"><ArrowLeftOutlined />返回列表</a-button
        ><a-button :loading="loading" @click="load"><ReloadOutlined />刷新</a-button
        ><a-button v-if="canStart" type="primary" :loading="action === 'start'" @click="runAction('start')"
          ><PlayCircleOutlined />启动任务</a-button
        ><a-button v-if="canPause" :loading="action === 'pause'" @click="runAction('pause')"><PauseOutlined />暂停</a-button
        ><a-button v-if="canResume" type="primary" :loading="action === 'resume'" @click="runAction('resume')"
          ><PlayCircleOutlined />恢复</a-button
        ><a-button v-if="canCancel" danger :loading="action === 'cancel'" @click="runAction('cancel')"><StopOutlined />取消</a-button>
        ><a-button v-if="canRetry" :loading="action === 'retry'" @click="runAction('retry')"><ReloadOutlined />重试失败步骤</a-button>
      </PageHeader>
      <a-alert v-if="error" type="error" :message="error" show-icon />
      <div v-if="loading && !snapshot" class="empty-state panel">正在读取 Mission 运行快照…</div>
      <div v-else-if="!snapshot" class="empty-state panel">
        该 Mission 还没有可查看的运行记录。请先通过 Copilot 或受控 Mission API 创建运行。
      </div>
      <template v-else>
        <div class="run-summary">
          <div class="summary-item panel">
            <span>运行状态</span><StatusTag :value="label(snapshot.run.status)" /><small>{{ snapshot.run.id }}</small>
          </div>
          <div class="summary-item panel">
            <span>项目范围</span><strong>{{ snapshot.mission.project_id }}</strong
            ><small>计划版本 v{{ snapshot.run.plan_version }}</small>
          </div>
          <div class="summary-item panel">
            <span>Celery Task</span><code>{{ snapshot.run.task_id ?? '尚未排队' }}</code
            ><small>当前节点：{{ snapshot.run.current_step_id ?? '—' }}</small>
          </div>
          <div class="summary-item panel">
            <span>错误</span><strong :class="{ danger: snapshot.run.error_code }">{{ snapshot.run.error_code ?? '无' }}</strong
            ><small>{{ snapshot.run.error_message ?? '没有错误记录' }}</small>
          </div>
        </div>
        <div class="detail-grid">
          <section class="steps-panel panel">
            <div class="section-head">
              <div>
                <h2>计划节点</h2>
                <p>节点顺序、Agent、状态和重试次数由运行快照提供。</p>
              </div>
              <span>{{ stepEntries.length }} 个节点</span>
            </div>
            <div v-if="stepEntries.length" class="step-list">
              <div v-for="[stepKey, step] in stepEntries" :key="stepKey" class="step-row">
                <span class="step-index">{{ stepKey }}</span>
                <div class="step-content">
                  <strong>{{ stepKey }}</strong
                  ><small>Step ID：{{ step.step_id }} · {{ step.agent_id ?? '受控 Agent' }} · 第 {{ step.attempt }} 次尝试</small>
                </div>
                <StatusTag :value="label(step.status)" /><span v-if="step.error_code" class="step-error">{{ step.error_code }}</span>
              </div>
            </div>
            <div v-else class="empty-inline">服务端尚未返回节点快照。</div>
            <div class="events-block">
              <div class="section-head">
                <div>
                  <h2>TaskEvent / SSE</h2>
                  <p>事件按 sequence 去重，断开后由刷新重新建立连接。</p>
                </div>
                <span>{{ events.length }} 条</span>
              </div>
              <div v-if="events.length" class="event-list">
                <div v-for="event in events" :key="event.sequence" class="event-row">
                  <code>#{{ event.sequence }}</code
                  ><strong>{{ event.event_type }}</strong
                  ><small>{{ event.created_at }}</small>
                </div>
              </div>
              <div v-else class="empty-inline">当前运行尚未返回事件。</div>
            </div>
            <div class="events-block">
              <div class="section-head">
                <div>
                  <h2>审计记录</h2>
                  <p>仅展示服务端脱敏后的 Mission 审计事件。</p>
                </div>
                <span>{{ auditEvents.length }} 条</span>
              </div>
              <div v-if="auditEvents.length" class="event-list">
                <div v-for="event in auditEvents" :key="event.id" class="event-row">
                  <code>{{ event.actor_id ?? 'system' }}</code
                  ><strong>{{ event.event_type }}</strong
                  ><small>{{ event.created_at }}</small>
                </div>
              </div>
              <div v-else class="empty-inline">当前运行暂无审计记录。</div>
            </div>
            <div class="events-block failure-panel">
              <div class="section-head">
                <div>
                  <h2>Failure Panel</h2>
                  <p>失败、重试、取消和未知结果均来自持久化运行快照，不会由前端推断为成功。</p>
                </div>
                <span>{{ stepEntries.filter(([, step]) => step.status === 'failed').length }} 个失败节点</span>
              </div>
              <div v-if="snapshot.run.error_code || stepEntries.some(([, step]) => step.error_code)" class="failure-list">
                <div v-if="snapshot.run.error_code" class="failure-row">
                  <strong>Run：{{ snapshot.run.error_code }}</strong
                  ><small>{{ snapshot.run.error_message ?? '服务端未提供错误详情' }}</small>
                </div>
                <div
                  v-for="[stepKey, step] in stepEntries.filter(([, item]) => item.error_code)"
                  :key="`failure-${stepKey}`"
                  class="failure-row"
                >
                  <strong>{{ stepKey }}：{{ step.error_code }}</strong
                  ><small>{{ step.status }}</small>
                </div>
              </div>
              <div v-else class="empty-inline">当前运行没有失败记录。</div>
            </div>
          </section>
          <aside class="context-panel panel">
            <h2>受控上下文</h2>
            <dl>
              <dt>Mission ID</dt>
              <dd>{{ snapshot.mission.id }}</dd>
              <dt>Run ID</dt>
              <dd>{{ snapshot.run.id }}</dd>
              <dt>Project ID</dt>
              <dd>{{ snapshot.mission.project_id }}</dd>
              <dt>人工取消请求</dt>
              <dd>{{ snapshot.run.cancel_requested ? '已请求' : '未请求' }}</dd>
            </dl>
            <div class="evidence-section">
              <h3>Evidence / Fact</h3>
              <div v-if="evidencePanel?.evidence.length" class="evidence-list">
                <div v-for="item in evidencePanel.evidence" :key="item.id" class="evidence-row">
                  <strong>{{ item.summary }}</strong
                  ><small>{{ item.ref.source_type }} · {{ item.ref.source_id }} · {{ item.validity }}</small>
                </div>
              </div>
              <div v-else class="evidence-empty">服务端暂无 Evidence 记录。</div>
            </div>
            <div class="evidence-section">
              <h3>Context Fact</h3>
              <div v-if="evidencePanel?.context_items.length" class="evidence-list">
                <div v-for="item in evidencePanel.context_items" :key="item.key" class="evidence-row">
                  <strong>{{ item.key }}</strong
                  ><small>{{ item.item_type }} · {{ JSON.stringify(item.value) }}</small>
                </div>
              </div>
              <div v-else class="evidence-empty">服务端暂无共享上下文。</div>
            </div>
            <div class="evidence-section">
              <h3>Artifact / Decision / Conflict</h3>
              <div class="evidence-counts">
                <span>Artifact {{ evidencePanel?.artifacts.length ?? 0 }}</span>
                <span>Decision {{ evidencePanel?.decisions.length ?? 0 }}</span>
                <span>Conflict {{ evidencePanel?.conflicts.length ?? 0 }}</span>
              </div>
              <div v-if="evidencePanel?.conflicts.length" class="evidence-row conflict-row">
                <strong>存在未解决冲突</strong><small>{{ evidencePanel.conflicts.map((item) => item.conflict_type).join(' · ') }}</small>
              </div>
            </div>
            <div class="evidence-section">
              <h3>Budget Usage</h3>
              <div class="evidence-counts">
                <span>Tool {{ evidencePanel?.budget_usage.tool_calls ?? 0 }}</span
                ><span>Workflow {{ evidencePanel?.budget_usage.workflow_runs ?? 0 }}</span
                ><span>Report {{ evidencePanel?.budget_usage.report_runs ?? 0 }}</span>
              </div>
            </div>
          </aside>
        </div>
      </template>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.mission-detail-page {
  height: 100%;
  overflow: auto;
  padding: 31px 5vw 48px;
}
.run-summary {
  display: grid;
  max-width: 1380px;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin: 0 auto 15px;
}
.summary-item {
  min-width: 0;
  padding: 15px;
}
.summary-item > span,
.summary-item small {
  display: block;
  color: #8aa7c4;
  font-size: 11px;
}
.summary-item strong,
.summary-item code {
  display: block;
  margin: 10px 0 5px;
  overflow: hidden;
  color: #e8f3ff;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.summary-item .danger,
.step-error {
  color: #ff8b8b;
}
.detail-grid {
  display: grid;
  max-width: 1380px;
  grid-template-columns: minmax(0, 1.65fr) minmax(260px, 0.8fr);
  gap: 15px;
  margin: 0 auto;
}
.steps-panel,
.context-panel {
  padding: 18px;
}
.section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--q-border);
}
.section-head h2,
.context-panel h2 {
  margin: 0 0 6px;
  color: #e9f3fe;
  font-size: 15px;
}
.section-head p {
  margin: 0;
  color: #7d9bb9;
  font-size: 11px;
}
.section-head > span {
  color: #8eb7dc;
  font-size: 11px;
}
.step-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px 0;
  border-bottom: 1px solid var(--q-border);
}
.step-index {
  min-width: 80px;
  color: #66b9ff;
  font-family: monospace;
  font-size: 11px;
}
.step-content {
  flex: 1;
  min-width: 0;
}
.step-content strong,
.step-content small {
  display: block;
}
.step-content strong {
  color: #e0edf9;
}
.step-content small {
  margin-top: 5px;
  color: #7898b5;
  font-size: 10px;
}
.events-block {
  margin-top: 22px;
}
.event-list {
  max-height: 260px;
  overflow: auto;
}
.event-row {
  display: grid;
  grid-template-columns: 55px minmax(0, 1fr) auto;
  gap: 10px;
  padding: 10px 0;
  border-bottom: 1px solid var(--q-border);
}
.event-row code,
.event-row strong,
.event-row small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.event-row code,
.event-row small {
  color: #7898b5;
  font-size: 10px;
}
.event-row strong {
  color: #dceafa;
  font-size: 11px;
}
.context-panel dl {
  margin: 12px 0 18px;
}
.context-panel dt {
  margin-top: 10px;
  color: #7f9dbb;
  font-size: 10px;
}
.context-panel dd {
  margin: 3px 0 0;
  overflow: hidden;
  color: #dbeafa;
  font-family: monospace;
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.evidence-empty {
  padding: 12px;
  border: 1px dashed #315b82;
  border-radius: 6px;
  color: #80a3c4;
  background: rgba(9, 37, 66, 0.35);
  font-size: 11px;
  line-height: 1.6;
}
.failure-panel {
  border-color: rgba(255, 105, 105, 0.35);
}
.failure-list,
.evidence-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.failure-row,
.evidence-row {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid var(--q-border);
  border-radius: 7px;
  background: rgba(4, 20, 39, 0.28);
}
.failure-row strong {
  color: var(--q-error);
}
.failure-row small,
.evidence-row small {
  color: var(--q-text-secondary);
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.evidence-section {
  margin-top: 18px;
}
.evidence-section h3 {
  margin: 0 0 9px;
  color: var(--q-text-primary);
  font-size: 13px;
}
.evidence-row strong {
  color: var(--q-text-primary);
  font-size: 12px;
}
.evidence-counts {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.evidence-counts span {
  padding: 5px 8px;
  border-radius: 5px;
  color: var(--q-cyan);
  background: rgba(66, 196, 232, 0.1);
  font-size: 11px;
}
.conflict-row {
  margin-top: 9px;
  border-color: rgba(255, 189, 89, 0.45);
}
.conflict-row strong {
  color: #ffcf75;
}
.empty-state,
.empty-inline {
  padding: 52px 20px;
  color: #89a6c1;
  text-align: center;
}
.empty-state {
  max-width: 1380px;
  margin: 0 auto;
}
.empty-inline {
  padding: 28px;
}
@media (max-width: 1100px) {
  .run-summary {
    grid-template-columns: repeat(2, 1fr);
  }
  .detail-grid {
    grid-template-columns: 1fr;
  }
}
</style>
