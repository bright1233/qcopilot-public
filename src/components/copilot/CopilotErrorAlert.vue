<script setup lang="ts">
defineProps<{ message: string; detail?: string }>()

const emit = defineEmits<{ retry: []; clear: [] }>()
</script>

<template>
  <a-alert class="copilot-error-alert" type="error" :message="message" show-icon closable @close="emit('clear')">
    <template #description>
      <span v-if="detail" class="copilot-error-detail">{{ detail }}</span>
    </template>
    <template #action><a-button size="small" @click="emit('retry')">重试</a-button></template>
  </a-alert>
</template>

<style scoped lang="scss">
.copilot-error-alert {
  display: flex;
  min-width: 0;
  margin: 0 0 8px;
  align-items: flex-start;
  overflow: hidden;
}
.copilot-error-alert :deep(.ant-alert-content) {
  min-width: 0;
  overflow: hidden;
}
.copilot-error-alert :deep(.ant-alert-message) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.copilot-error-alert :deep(.ant-alert-description) {
  overflow: hidden;
  color: var(--q-text-muted);
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.copilot-error-detail {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
