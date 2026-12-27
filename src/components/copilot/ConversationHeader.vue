<script setup lang="ts">
import { DeleteOutlined, EllipsisOutlined, HistoryOutlined, PlusOutlined } from '@ant-design/icons-vue'
import type { CopilotMode } from '@/types'
import { modeLabels } from '@/stores/copilot'

defineProps<{
  conversationTitle: string
  projectName: string
  mode: CopilotMode
  historyOpen: boolean
}>()

const emit = defineEmits<{
  history: []
  newConversation: []
  clearMessages: []
}>()
</script>

<template>
  <div class="conversation-header">
    <div class="conversation-heading">
      <strong :title="conversationTitle">{{ conversationTitle }}</strong>
      <span :title="projectName"><i />{{ projectName }}<b>·</b>{{ modeLabels[mode] }}</span>
    </div>
    <div class="conversation-actions">
      <button type="button" :class="{ active: historyOpen }" title="会话历史" aria-label="会话历史" @click="emit('history')">
        <HistoryOutlined />
      </button>
      <button type="button" title="新建会话" aria-label="新建会话" @click="emit('newConversation')"><PlusOutlined /></button>
      <a-dropdown placement="bottomRight" :trigger="['click']">
        <button type="button" title="更多操作" aria-label="更多操作"><EllipsisOutlined /></button>
        <template #overlay>
          <a-menu>
            <a-menu-item key="clear" @click="emit('clearMessages')"><DeleteOutlined />清空当前消息</a-menu-item>
          </a-menu>
        </template>
      </a-dropdown>
    </div>
  </div>
</template>

<style scoped lang="scss">
.conversation-header {
  display: flex;
  min-width: 0;
  min-height: 58px;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 2px 9px;
  border-bottom: 1px solid var(--q-border);
}
.conversation-heading {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 5px;
}
.conversation-heading strong {
  overflow: hidden;
  color: var(--q-text-primary);
  font-size: 13px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.conversation-heading span {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 5px;
  overflow: hidden;
  color: var(--q-text-muted);
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.conversation-heading span i {
  width: 6px;
  height: 6px;
  flex: 0 0 6px;
  border-radius: 50%;
  background: var(--q-primary);
}
.conversation-heading span b {
  color: var(--q-border-strong);
  font-weight: 400;
}
.conversation-actions {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 3px;
}
.conversation-actions button {
  display: grid;
  width: 29px;
  height: 29px;
  place-items: center;
  border: 0;
  border-radius: 6px;
  color: var(--q-text-secondary);
  background: transparent;
  cursor: pointer;
}
.conversation-actions button:hover,
.conversation-actions button.active {
  color: var(--q-primary-hover);
  background: var(--q-control-hover);
}
</style>
