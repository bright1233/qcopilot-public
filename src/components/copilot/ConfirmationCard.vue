<script setup lang="ts">
import { CheckOutlined, CloseOutlined } from '@ant-design/icons-vue'
import type { ConfirmationPayload } from '@/types'

defineProps<{ payload: ConfirmationPayload }>()
const emit = defineEmits<{ confirm: []; cancel: [] }>()
</script>

<template>
  <div class="confirmation-card">
    <div class="confirmation-title">
      <strong>{{ payload.title }}</strong
      ><span>等待确认</span>
    </div>
    <p>{{ payload.question ?? '工作流已生成，确认后将继续执行。' }}</p>
    <ol v-if="payload.plan?.steps?.length">
      <li v-for="step in payload.plan.steps" :key="step.id ?? step.order">{{ step.description ?? step.action ?? step.tool_name }}</li>
    </ol>
    <div class="confirmation-actions">
      <a-button type="primary" size="small" @click="emit('confirm')"><CheckOutlined />确认执行</a-button>
      <a-button size="small" @click="emit('cancel')"><CloseOutlined />取消</a-button>
    </div>
  </div>
</template>

<style scoped lang="scss">
.confirmation-card {
  margin: 0 0 14px 32px;
  padding: 12px;
  border: 1px solid rgba(245, 181, 66, 0.52);
  border-radius: 8px;
  background: var(--q-warning-bg);
}
.confirmation-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--q-text-primary);
  font-size: 12px;
}
.confirmation-title span {
  color: var(--q-warning);
  font-size: 10px;
}
.confirmation-card p,
.confirmation-card li {
  color: var(--q-text-secondary);
  font-size: 11px;
  line-height: 1.6;
}
.confirmation-card ol {
  margin: 8px 0 0;
  padding-left: 19px;
}
.confirmation-actions {
  display: flex;
  gap: 6px;
  margin-top: 10px;
}
.confirmation-actions .ant-btn {
  font-size: 10px;
}
</style>
