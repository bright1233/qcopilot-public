<script setup lang="ts">
import ModeSelector from '@/components/copilot/ModeSelector.vue'
import ChatComposer from '@/components/copilot/ChatComposer.vue'

defineProps<{ disabled: boolean }>()

const emit = defineEmits<{ send: [message: string]; stop: [] }>()
</script>

<template>
  <div class="composer-area">
    <ChatComposer :disabled="disabled" @send="emit('send', $event)" @stop="emit('stop')">
      <template #tools>
        <ModeSelector compact />
        <span class="keyboard-hint">Enter 发送 · Shift+Enter 换行</span>
      </template>
    </ChatComposer>
  </div>
</template>

<style scoped lang="scss">
.composer-area {
  flex: 0 0 auto;
  min-width: 0;
  padding-top: 8px;
  border-top: 1px solid var(--q-border);
}
.keyboard-hint {
  align-self: center;
  color: var(--q-text-muted);
  font-size: 10px;
  white-space: nowrap;
}
@media (max-width: 420px) {
  .keyboard-hint {
    display: none;
  }
}
</style>
