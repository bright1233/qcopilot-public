<script setup lang="ts">
import { ref } from 'vue'
import { SendOutlined, StopOutlined } from '@ant-design/icons-vue'

const emit = defineEmits<{ send: [message: string]; stop: [] }>()
const message = ref('')

const send = (): void => {
  if (!message.value.trim()) return
  emit('send', message.value)
  message.value = ''
}
const handleKeydown = (event: KeyboardEvent): void => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    send()
  }
}
</script>

<template>
  <div class="composer-wrap">
    <a-textarea
      v-model:value="message"
      :auto-size="{ minRows: 2, maxRows: 4 }"
      placeholder="描述要查询、分析或生成的内容…"
      @keydown="handleKeydown"
    />
    <div class="composer-actions">
      <div class="composer-tools"><slot name="tools" /></div>
      <button v-if="!$attrs.disabled" class="send-button" type="button" :disabled="!message.trim()" @click="send"><SendOutlined /></button>
      <button v-else class="send-button stop" type="button" @click="emit('stop')"><StopOutlined /></button>
    </div>
  </div>
</template>

<style scoped lang="scss">
.composer-wrap {
  padding: 10px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  background: var(--q-control-bg);
}
.composer-wrap :deep(.ant-input) {
  resize: none;
  border: 0 !important;
  box-shadow: none !important;
  background: transparent !important;
}
.composer-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 5px;
}
.composer-tools {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 10px;
}
.composer-tools button {
  display: flex;
  align-items: center;
  gap: 4px;
  border: 0;
  color: var(--q-text-secondary);
  background: transparent;
  font-size: 12px;
  cursor: pointer;
}
.composer-tools button:hover {
  color: var(--q-text-primary);
}
.send-button {
  display: grid;
  width: 36px;
  height: 36px;
  place-items: center;
  border: 0;
  border-radius: 50%;
  color: var(--q-text-on-primary);
  background: linear-gradient(135deg, #408cf4, #1f62d2);
  font-size: 18px;
  cursor: pointer;
}
.send-button:disabled {
  color: var(--q-text-muted);
  background: var(--q-bg-surface-raised);
  cursor: not-allowed;
}
.send-button.stop {
  background: #8a3f52;
}
</style>
