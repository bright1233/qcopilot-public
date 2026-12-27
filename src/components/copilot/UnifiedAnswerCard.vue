<script setup lang="ts">
import { computed, ref } from 'vue'
import { CheckCircleOutlined, ExclamationCircleOutlined, LoadingOutlined, RightOutlined } from '@ant-design/icons-vue'
import TextMessage from '@/components/copilot/TextMessage.vue'
import QueryResultCard from '@/components/copilot/QueryResultCard.vue'
import RagAnswerCard from '@/components/copilot/RagAnswerCard.vue'
import WorkflowPlanCard from '@/components/copilot/WorkflowPlanCard.vue'
import WorkflowExecutionCard from '@/components/copilot/WorkflowExecutionCard.vue'
import ReportTaskCard from '@/components/copilot/ReportTaskCard.vue'
import McpToolCard from '@/components/copilot/McpToolCard.vue'
import ConfirmationCard from '@/components/copilot/ConfirmationCard.vue'
import type {
  ConfirmationPayload,
  CopilotMode,
  QueryResultPayload,
  RagAnswerPayload,
  ReportTaskPayload,
  UnifiedAnswerPayload,
  UnifiedResponseSection,
  WorkflowExecutionPayload,
  WorkflowPlanPayload,
  McpToolPayload,
} from '@/types'

const props = defineProps<{
  payload: UnifiedAnswerPayload
  createdAt: string
  addedLayerIds: string[]
}>()

const emit = defineEmits<{
  addLayer: [layerId: string]
  confirm: []
  executeWorkflow: [payload: WorkflowPlanPayload]
  cancel: []
  viewWorkflow: [payload: WorkflowPlanPayload]
  editWorkflow: [payload: WorkflowPlanPayload]
  selectWorkflowCandidate: [payload: WorkflowPlanPayload, workflowId: string]
  viewSources: []
  editQuery: [payload: QueryResultPayload]
  retryWorkflow: []
}>()

const detailsOpen = ref(false)
const modeLabels: Record<CopilotMode, string> = {
  chat: '智能问答',
  query: '智能问数',
  rag: '知识库问答',
  workflow: '工作流规划',
  report: '报告生成',
}
const statusLabels = {
  running: '处理中',
  completed: '已完成',
  failed: '执行失败',
  waiting_user: '等待确认',
} as const

const ragSections = computed(() => props.payload.sections.filter((section) => section.type === 'rag_answer'))
const hasActionablePlan = computed(() =>
  props.payload.sections.some(
    (section) => section.type === 'workflow_plan' || (section.type === 'query_result' && section.payload.requiresConfirmation),
  ),
)
const visibleSections = computed(() => {
  const sections = props.payload.sections.filter((section) => !(section.type === 'confirmation' && hasActionablePlan.value))
  // Replayed event streams can contain repeated confirmations. Keep the most
  // recent one when there is no plan/result card that owns the approval action.
  const confirmations = sections.filter((section) => section.type === 'confirmation')
  if (confirmations.length <= 1) return sections
  const latest = confirmations[confirmations.length - 1]
  return sections.filter((section) => section.type !== 'confirmation' || section.id === latest.id)
})

const primarySection = computed(() => {
  const sections = visibleSections.value.filter((section) => section.type !== 'rag_answer' && section.type !== 'mcp_tool')
  const priorities: Record<UnifiedAnswerPayload['status'], UnifiedResponseSection['type'][]> = {
    waiting_user: ['workflow_plan', 'query_result', 'report_task', 'confirmation', 'workflow_execution'],
    running: ['workflow_execution', 'report_task', 'workflow_plan', 'query_result', 'confirmation'],
    completed: ['query_result', 'workflow_execution', 'report_task', 'workflow_plan', 'confirmation'],
    failed: ['error', 'workflow_execution', 'report_task', 'workflow_plan', 'query_result', 'confirmation'],
  }
  for (const type of priorities[props.payload.status]) {
    const section = [...sections].reverse().find((item) => item.type === type)
    if (section) return section
  }
  return sections[sections.length - 1] ?? null
})

const hasDetails = computed(() => visibleSections.value.length > 0 || ragSections.value.length > 0)
const canRetryWorkflow = computed(
  () => props.payload.status === 'failed' && (props.payload.error ?? '').includes('工作流规划'),
)
const sourceCount = computed(() =>
  ragSections.value.reduce((total, section) => {
    return total + (section.type === 'rag_answer' ? section.payload.sources.length : 0)
  }, 0),
)
const detailsTitle = computed(() => `${modeLabels[props.payload.mode]}详情`)
const drawerWidth = computed(() => Math.min(520, Math.max(320, Math.round(window.innerWidth * 0.42))))
const isAdded = (payload: QueryResultPayload): boolean => Boolean(payload.layerId && props.addedLayerIds.includes(payload.layerId))
const sectionPayload = (section: UnifiedResponseSection): unknown => ('payload' in section ? section.payload : undefined)
const ragPayload = (section: UnifiedResponseSection): RagAnswerPayload => sectionPayload(section) as RagAnswerPayload
const queryPayload = (section: UnifiedResponseSection): QueryResultPayload => sectionPayload(section) as QueryResultPayload
const workflowPlanPayload = (section: UnifiedResponseSection): WorkflowPlanPayload => sectionPayload(section) as WorkflowPlanPayload
const workflowExecutionPayload = (section: UnifiedResponseSection): WorkflowExecutionPayload =>
  sectionPayload(section) as WorkflowExecutionPayload
const reportPayload = (section: UnifiedResponseSection): ReportTaskPayload => sectionPayload(section) as ReportTaskPayload
const mcpPayload = (section: UnifiedResponseSection): McpToolPayload => sectionPayload(section) as McpToolPayload
const confirmationPayload = (section: UnifiedResponseSection): ConfirmationPayload => sectionPayload(section) as ConfirmationPayload
</script>

<template>
  <article class="unified-answer" :class="`is-${payload.status}`">
    <header class="answer-head">
      <span class="assistant-avatar">Q</span>
      <div class="answer-title">
        <strong>QCopilot</strong>
        <span class="mode-tag">{{ modeLabels[payload.mode] }}</span>
        <time>{{ new Date(createdAt).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) }}</time>
      </div>
      <span class="answer-status">
        <LoadingOutlined v-if="payload.status === 'running'" />
        <ExclamationCircleOutlined v-else-if="payload.status === 'failed'" />
        <CheckCircleOutlined v-else-if="payload.status === 'completed'" />
        {{ statusLabels[payload.status] }}
      </span>
    </header>

    <div v-if="payload.content" class="answer-content">
      <TextMessage :content="payload.content" role="assistant" :created-at="createdAt" />
    </div>
    <div v-else-if="payload.status === 'running'" class="answer-placeholder"><LoadingOutlined /> 正在理解问题并组织回答…</div>
    <div v-else-if="payload.status === 'failed'" class="answer-error">{{ payload.error ?? '任务执行失败，请稍后重试。' }}</div>
    <button v-if="canRetryWorkflow" type="button" class="retry-workflow" @click="emit('retryWorkflow')">
      切换到“工作流规划”并重试
    </button>

    <div v-if="primarySection" class="primary-section">
      <QueryResultCard
        v-if="primarySection.type === 'query_result'"
        :payload="queryPayload(primarySection)"
        :added="isAdded(queryPayload(primarySection))"
        compact
        @add="emit('addLayer', queryPayload(primarySection).layerId)"
        @confirm="emit('confirm')"
        @edit="emit('editQuery', $event)"
      />
      <WorkflowPlanCard
        v-else-if="primarySection.type === 'workflow_plan'"
        :payload="workflowPlanPayload(primarySection)"
        compact
        @execute="emit('executeWorkflow', $event)"
        @view="emit('viewWorkflow', $event)"
        @edit="emit('editWorkflow', $event)"
        @select-candidate="emit('selectWorkflowCandidate', workflowPlanPayload(primarySection), $event)"
      />
      <WorkflowExecutionCard
        v-else-if="primarySection.type === 'workflow_execution'"
        :payload="workflowExecutionPayload(primarySection)"
        compact
      />
      <ReportTaskCard v-else-if="primarySection.type === 'report_task'" :payload="reportPayload(primarySection)" compact />
      <ConfirmationCard
        v-else-if="primarySection.type === 'confirmation'"
        :payload="confirmationPayload(primarySection)"
        @confirm="emit('confirm')"
        @cancel="emit('cancel')"
      />
      <div v-else-if="primarySection.type === 'error'" class="detail-error">{{ primarySection.content }}</div>
    </div>

    <div v-if="hasDetails" class="answer-footer">
      <span v-if="sourceCount">{{ sourceCount }} 条知识来源</span>
      <button type="button" @click="detailsOpen = true">
        查看{{ sourceCount ? '来源与' : '' }}任务详情
        <span v-if="visibleSections.length > 1">· {{ visibleSections.length }} 项</span>
        <RightOutlined />
      </button>
    </div>

    <a-drawer v-model:open="detailsOpen" :title="detailsTitle" placement="right" :width="drawerWidth">
      <div class="drawer-status" :class="`is-${payload.status}`">
        <span>{{ statusLabels[payload.status] }}</span>
        <span v-if="payload.progress > 0 && payload.status !== 'completed'">{{ payload.progress }}%</span>
      </div>
      <section v-for="section in ragSections" :key="section.id" class="detail-section">
        <RagAnswerCard :payload="ragPayload(section)" @view-sources="emit('viewSources')" />
      </section>
      <section v-for="section in visibleSections" :key="section.id" class="detail-section">
        <QueryResultCard
          v-if="section.type === 'query_result'"
          :payload="queryPayload(section)"
          :added="isAdded(queryPayload(section))"
          @add="emit('addLayer', queryPayload(section).layerId)"
          @confirm="emit('confirm')"
          @edit="emit('editQuery', $event)"
        />
        <WorkflowPlanCard
          v-else-if="section.type === 'workflow_plan'"
          :payload="workflowPlanPayload(section)"
          @confirm="emit('confirm')"
          @execute="emit('executeWorkflow', $event)"
          @cancel="emit('cancel')"
          @view="emit('viewWorkflow', $event)"
          @edit="emit('editWorkflow', $event)"
          @select-candidate="emit('selectWorkflowCandidate', workflowPlanPayload(section), $event)"
        />
        <WorkflowExecutionCard v-else-if="section.type === 'workflow_execution'" :payload="workflowExecutionPayload(section)" />
        <ReportTaskCard v-else-if="section.type === 'report_task'" :payload="reportPayload(section)" />
        <McpToolCard v-else-if="section.type === 'mcp_tool'" :payload="mcpPayload(section)" />
        <ConfirmationCard
          v-else-if="section.type === 'confirmation'"
          :payload="confirmationPayload(section)"
          @confirm="emit('confirm')"
          @cancel="emit('cancel')"
        />
        <div v-else-if="section.type === 'error'" class="detail-error">{{ section.content }}</div>
      </section>
      <a-empty v-if="!visibleSections.length && !ragSections.length" description="暂无任务详情" />
    </a-drawer>
  </article>
</template>

<style scoped lang="scss">
.unified-answer {
  margin: 0 0 12px 30px;
  padding: 10px 11px 8px;
  border: 1px solid var(--q-border);
  border-radius: 9px;
  background: var(--q-bg-surface-soft);
}
.answer-head {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 7px;
}
.assistant-avatar {
  display: grid;
  flex: 0 0 22px;
  width: 22px;
  height: 22px;
  place-items: center;
  border-radius: 7px;
  color: var(--q-text-inverse);
  background: #46a5e6;
  font-size: 10px;
  font-weight: 800;
}
.answer-title {
  display: flex;
  min-width: 0;
  flex: 1;
  align-items: center;
  gap: 7px;
}
.answer-title strong {
  color: var(--q-text-primary);
  font-size: 12px;
}
.answer-title time {
  color: var(--q-text-muted);
  font-size: 10px;
}
.mode-tag {
  max-width: 115px;
  overflow: hidden;
  padding: 2px 6px;
  border-radius: 10px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.answer-status {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--q-success);
  font-size: 10px;
  white-space: nowrap;
}
.is-running .answer-status,
.drawer-status.is-running {
  color: var(--q-primary-hover);
}
.is-waiting_user .answer-status,
.drawer-status.is-waiting_user {
  color: var(--q-warning);
}
.is-failed .answer-status,
.drawer-status.is-failed {
  color: var(--q-danger);
}
.answer-content {
  margin-top: 8px;
}
.answer-content :deep(.message) {
  margin: 0;
}
.answer-content :deep(.assistant-avatar),
.answer-content :deep(.message-label) {
  display: none;
}
.answer-content :deep(.message-body) {
  max-width: 100%;
}
.answer-content :deep(.message-content) {
  padding: 0;
  border: 0;
  background: transparent;
}
.answer-placeholder,
.answer-error {
  margin-top: 8px;
  color: var(--q-text-secondary);
  font-size: 11px;
  line-height: 1.6;
}
.answer-error,
.detail-error {
  color: var(--q-danger);
}
.retry-workflow {
  margin-top: 8px;
  padding: 5px 10px;
  border: 1px solid var(--q-primary);
  border-radius: 5px;
  color: var(--q-primary);
  background: transparent;
  cursor: pointer;
}
.primary-section {
  margin-top: 9px;
}
.primary-section :deep(.confirmation-card) {
  margin-left: 0;
}
.answer-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 8px;
  padding-top: 7px;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-muted);
  font-size: 10px;
}
.answer-footer button {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 0;
  border: 0;
  color: var(--q-primary-hover);
  background: transparent;
  font-size: 10px;
  cursor: pointer;
}
.detail-section {
  margin-bottom: 14px;
}
.detail-section :deep(.plan-card),
.detail-section :deep(.execution-card),
.detail-section :deep(.report-card),
.detail-section :deep(.query-card) {
  margin-left: 0;
}
.drawer-status {
  display: flex;
  justify-content: space-between;
  margin-bottom: 12px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--q-border);
  color: var(--q-success);
  font-size: 11px;
}
@media (max-width: 420px) {
  .unified-answer {
    margin-left: 24px;
  }
  .answer-title time {
    display: none;
  }
}
</style>
