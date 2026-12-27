<script setup lang="ts">
import { CheckCircleOutlined, LoadingOutlined } from '@ant-design/icons-vue'
import type { WorkflowExecutionPayload } from '@/types'
withDefaults(defineProps<{ payload: WorkflowExecutionPayload; compact?: boolean }>(), { compact: false })
</script>

<template>
  <div class="execution-card" :class="{ compact }">
    <div class="execution-head">
      <span class="execution-icon"><LoadingOutlined /></span>
      <div>
        <strong>{{ payload.title }}</strong
        ><small>{{ compact ? '工作流执行中' : '空间处理步骤' }}</small>
      </div>
      <b>{{ payload.progress }}%</b>
    </div>
    <div class="execution-bar"><i :style="{ width: `${payload.progress}%` }" /></div>
    <div v-if="!compact" class="execution-steps">
      <span v-for="step in payload.steps" :key="step.label" :class="step.status">
        <CheckCircleOutlined v-if="step.status === 'completed'" />
        <LoadingOutlined v-else-if="step.status === 'running'" />
        <i v-else />{{ step.label }}
      </span>
    </div>
  </div>
</template>

<style scoped lang="scss">
.execution-card {
  margin: 0 0 14px 32px;
  padding: 12px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  background: var(--q-bg-surface-soft);
}
.execution-card.compact {
  margin: 0;
  padding: 10px;
  border-color: var(--q-border);
  background: var(--q-bg-surface);
}
.execution-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.execution-icon {
  color: var(--q-primary-hover);
  font-size: 17px;
}
.execution-head div {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
}
.execution-head strong {
  color: var(--q-text-primary);
  font-size: 12px;
}
.execution-head small {
  color: var(--q-text-muted);
  font-size: 10px;
}
.execution-head > b {
  color: var(--q-primary-hover);
  font-size: 12px;
}
.execution-bar {
  height: 6px;
  margin: 12px 0;
  overflow: hidden;
  border-radius: 4px;
  background: var(--q-status-active-bg);
}
.execution-bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--q-primary);
}
.execution-steps {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 13px;
  padding-top: 9px;
  border-top: 1px solid var(--q-border);
}
.execution-steps span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--q-text-muted);
  font-size: 10px;
}
.execution-steps span i {
  width: 6px;
  height: 6px;
  border: 1px solid currentColor;
  border-radius: 50%;
}
.execution-steps .completed {
  color: var(--q-success);
}
.execution-steps .running {
  color: var(--q-primary-hover);
}
</style>
