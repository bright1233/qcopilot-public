<script setup lang="ts">
import TextMessage from '@/components/copilot/TextMessage.vue'
import StatusMessage from '@/components/copilot/StatusMessage.vue'
import QueryResultCard from '@/components/copilot/QueryResultCard.vue'
import RagAnswerCard from '@/components/copilot/RagAnswerCard.vue'
import WorkflowPlanCard from '@/components/copilot/WorkflowPlanCard.vue'
import WorkflowExecutionCard from '@/components/copilot/WorkflowExecutionCard.vue'
import ReportTaskCard from '@/components/copilot/ReportTaskCard.vue'
import McpToolCard from '@/components/copilot/McpToolCard.vue'
import ConfirmationCard from '@/components/copilot/ConfirmationCard.vue'
import UnifiedAnswerCard from '@/components/copilot/UnifiedAnswerCard.vue'
import type {
  ConfirmationPayload,
  CopilotMessage,
  McpToolPayload,
  QueryResultPayload,
  RagAnswerPayload,
  ReportTaskPayload,
  StatusPayload,
  UnifiedAnswerPayload,
  WorkflowExecutionPayload,
  WorkflowPlanPayload,
} from '@/types'

defineProps<{ message: CopilotMessage; addedLayerIds: string[] }>()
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
</script>

<template>
  <TextMessage
    v-if="message.type === 'text' && message.content"
    :content="message.content"
    :role="message.role"
    :created-at="message.createdAt"
  />
  <UnifiedAnswerCard
    v-else-if="message.type === 'response' && message.payload"
    :payload="message.payload as UnifiedAnswerPayload"
    :created-at="message.createdAt"
    :added-layer-ids="addedLayerIds"
    @add-layer="emit('addLayer', $event)"
    @confirm="emit('confirm')"
    @edit-query="emit('editQuery', $event)"
    @execute-workflow="emit('executeWorkflow', $event)"
    @cancel="emit('cancel')"
    @view-workflow="emit('viewWorkflow', $event)"
    @edit-workflow="emit('editWorkflow', $event)"
    @select-workflow-candidate="(payload, workflowId) => emit('selectWorkflowCandidate', payload, workflowId)"
    @view-sources="emit('viewSources')"
    @retry-workflow="emit('retryWorkflow')"
  />
  <StatusMessage v-else-if="message.type === 'status' && message.payload" :payload="message.payload as StatusPayload" />
  <QueryResultCard
    v-else-if="message.type === 'query_result' && message.payload"
    :payload="message.payload as QueryResultPayload"
    :added="
      Boolean((message.payload as QueryResultPayload).layerId && addedLayerIds.includes((message.payload as QueryResultPayload).layerId))
    "
    @add="emit('addLayer', (message.payload as QueryResultPayload).layerId)"
    @confirm="emit('confirm')"
    @edit="emit('editQuery', $event)"
  />
  <RagAnswerCard
    v-else-if="message.type === 'rag_answer' && message.payload"
    :payload="message.payload as RagAnswerPayload"
    @view-sources="emit('viewSources')"
  />
  <WorkflowPlanCard
    v-else-if="message.type === 'workflow_plan' && message.payload"
    :payload="message.payload as WorkflowPlanPayload"
    @confirm="emit('confirm')"
    @execute="emit('executeWorkflow', $event)"
    @cancel="emit('cancel')"
    @view="emit('viewWorkflow', $event)"
    @edit="emit('editWorkflow', $event)"
    @select-candidate="emit('selectWorkflowCandidate', message.payload as WorkflowPlanPayload, $event)"
  />
  <WorkflowExecutionCard
    v-else-if="message.type === 'workflow_execution' && message.payload"
    :payload="message.payload as WorkflowExecutionPayload"
  />
  <ReportTaskCard v-else-if="message.type === 'report_task' && message.payload" :payload="message.payload as ReportTaskPayload" />
  <McpToolCard v-else-if="message.type === 'mcp_tool' && message.payload" :payload="message.payload as McpToolPayload" />
  <ConfirmationCard
    v-else-if="message.type === 'confirmation' && message.payload"
    :payload="message.payload as ConfirmationPayload"
    @confirm="emit('confirm')"
    @cancel="emit('cancel')"
  />
</template>
