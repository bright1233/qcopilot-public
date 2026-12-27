<script setup lang="ts">
import MessageRenderer from '@/components/copilot/MessageRenderer.vue'
import type { CopilotMessage, QueryResultPayload, WorkflowPlanPayload } from '@/types'

defineProps<{
  messages: CopilotMessage[]
  addedLayerIds: string[]
  isSending: boolean
  suggestions: string[]
}>()

const emit = defineEmits<{
  addLayer: [layerId: string]
  confirm: []
  editQuery: [payload: QueryResultPayload]
  cancel: []
  executeWorkflow: [payload: WorkflowPlanPayload]
  viewWorkflow: [payload: WorkflowPlanPayload]
  editWorkflow: [payload: WorkflowPlanPayload]
  selectWorkflowCandidate: [payload: WorkflowPlanPayload, workflowId: string]
  viewSources: []
  retryWorkflow: []
  suggestion: [value: string]
}>()
</script>

<template>
  <div class="message-list">
    <MessageRenderer
      v-for="message in messages"
      :key="message.id"
      :message="message"
      :added-layer-ids="addedLayerIds"
      @add-layer="emit('addLayer', $event)"
      @confirm="emit('confirm')"
      @edit-query="emit('editQuery', $event)"
      @cancel="emit('cancel')"
      @execute-workflow="emit('executeWorkflow', $event)"
      @view-workflow="emit('viewWorkflow', $event)"
      @edit-workflow="emit('editWorkflow', $event)"
      @select-workflow-candidate="(payload, workflowId) => emit('selectWorkflowCandidate', payload, workflowId)"
      @view-sources="emit('viewSources')"
      @retry-workflow="emit('retryWorkflow')"
    />
    <div v-if="isSending" class="typing"><span /><span /><span /> QCopilot 正在分析...</div>
    <div v-if="messages.length <= 1 && !isSending" class="suggestions">
      <div class="suggestion-title">您可以尝试以下任务</div>
      <button v-for="suggestion in suggestions" :key="suggestion" type="button" @click="emit('suggestion', suggestion)">
        {{ suggestion }} <span>›</span>
      </button>
    </div>
  </div>
</template>

<style scoped lang="scss">
.message-list {
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  overflow-x: hidden;
  padding: 6px 2px 12px;
}
.message-list :deep(.message),
.message-list :deep(.message-body),
.message-list :deep(.message-content) {
  min-width: 0;
}
.message-list :deep(.message-content) {
  max-width: 100%;
}
.message-list::-webkit-scrollbar {
  width: 4px;
}
.message-list::-webkit-scrollbar-thumb {
  border-radius: 3px;
  background: var(--q-border-strong);
}
.typing {
  display: flex;
  align-items: center;
  gap: 4px;
  margin: 10px 0 14px 32px;
  color: var(--q-text-secondary);
  font-size: 11px;
}
.typing span {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #57a8f3;
  animation: pulse 1.1s infinite ease-in-out;
}
.typing span:nth-child(2) {
  animation-delay: 0.15s;
}
.typing span:nth-child(3) {
  animation-delay: 0.3s;
}
@keyframes pulse {
  0%,
  80%,
  100% {
    opacity: 0.3;
    transform: scale(0.7);
  }
  40% {
    opacity: 1;
    transform: scale(1);
  }
}
.suggestions {
  margin: 10px 0 10px 32px;
  padding: 9px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  background: var(--q-bg-surface-soft);
}
.suggestion-title {
  margin-bottom: 8px;
  color: var(--q-text-secondary);
  font-size: 11px;
}
.suggestions button {
  display: flex;
  width: 100%;
  align-items: center;
  justify-content: space-between;
  margin-top: 5px;
  padding: 8px 9px;
  border: 1px solid var(--q-border);
  border-radius: 5px;
  color: var(--q-text-secondary);
  background: var(--q-control-bg);
  font-size: 11px;
  text-align: left;
  cursor: pointer;
}
.suggestions button:hover {
  border-color: var(--q-primary);
  color: var(--q-text-primary);
  background: var(--q-control-hover);
}
.suggestions button span {
  color: var(--q-primary-hover);
  font-size: 17px;
}
</style>
