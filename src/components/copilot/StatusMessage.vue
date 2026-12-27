<script setup lang="ts">
import type { StatusPayload } from '@/types'

defineProps<{ payload: StatusPayload }>()
</script>

<template>
  <div class="status-card">
    <div class="status-card-head">
      <span class="assistant-avatar">Q</span><strong>{{ payload.title }}</strong
      ><span class="done-tag">已完成</span>
    </div>
    <div class="status-steps">
      <span v-for="step in payload.steps" :key="step.label" class="status-step"><i>✓</i>{{ step.label }}</span>
    </div>
  </div>
</template>

<style scoped lang="scss">
.status-card {
  margin: 0 0 14px 32px;
  padding: 11px 12px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  background: var(--q-bg-surface-soft);
}
.status-card-head {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--q-text-primary);
}
.assistant-avatar {
  display: grid;
  width: 21px;
  height: 21px;
  place-items: center;
  border-radius: 6px;
  color: var(--q-text-inverse);
  background: #63c8ef;
  font-size: 10px;
  font-weight: 800;
}
.status-card-head strong {
  flex: 1;
  font-size: 13px;
}
.done-tag {
  color: var(--q-success);
  font-size: 11px;
}
.status-steps {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 14px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--q-border);
}
.status-step {
  color: var(--q-text-secondary);
  font-size: 11px;
}
.status-step i {
  display: inline-grid;
  width: 14px;
  height: 14px;
  margin-right: 4px;
  place-items: center;
  border-radius: 50%;
  color: var(--q-text-inverse);
  background: var(--q-success);
  font-size: 9px;
  font-style: normal;
}
</style>
