<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { CloseOutlined, EditOutlined, InboxOutlined, PlusOutlined, RollbackOutlined, SearchOutlined } from '@ant-design/icons-vue'
import { modeLabels } from '@/stores/copilot'
import type { ConversationSummary } from '@/types'

const props = defineProps<{
  open: boolean
  conversations: ConversationSummary[]
  activeConversationId: string | null
  loading: boolean
  error: string
  query: string
  includeArchived: boolean
}>()

const emit = defineEmits<{
  close: []
  newConversation: []
  queryChange: [query: string]
  scopeChange: [includeArchived: boolean, query: string]
  select: [conversation: ConversationSummary]
  rename: [conversationId: string, title: string]
  archive: [conversation: ConversationSummary]
}>()

const renamingConversationId = ref<string | null>(null)
const renameDraft = ref('')
const renameInput = ref<HTMLInputElement | null>(null)
const filteredConversations = computed(() => {
  const keyword = props.query.trim().toLowerCase()
  if (!keyword) return props.conversations
  return props.conversations.filter((item) => item.title.toLowerCase().includes(keyword))
})

const formatConversationTime = (conversation: ConversationSummary): string => {
  const value = conversation.lastMessageAt ?? conversation.updatedAt ?? conversation.createdAt
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '时间未知'
  const now = new Date()
  if (date.toDateString() === now.toDateString()) return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  const yesterday = new Date(now)
  yesterday.setDate(now.getDate() - 1)
  if (date.toDateString() === yesterday.toDateString()) return '昨天'
  const sameYear = date.getFullYear() === now.getFullYear()
  return date.toLocaleDateString(
    'zh-CN',
    sameYear ? { month: '2-digit', day: '2-digit' } : { year: 'numeric', month: '2-digit', day: '2-digit' },
  )
}

const formatConversationTimeFull = (conversation: ConversationSummary): string => {
  const value = conversation.lastMessageAt ?? conversation.updatedAt ?? conversation.createdAt
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '时间未知' : date.toLocaleString('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
}

const beginRename = async (conversation: ConversationSummary): Promise<void> => {
  renamingConversationId.value = conversation.id
  renameDraft.value = conversation.title
  await nextTick()
  renameInput.value?.focus()
  renameInput.value?.select()
}

const commitRename = (): void => {
  const conversationId = renamingConversationId.value
  const title = renameDraft.value.trim()
  renamingConversationId.value = null
  if (conversationId && title) emit('rename', conversationId, title)
}
</script>

<template>
  <div v-if="props.open" class="history-drawer">
    <div class="history-header">
      <div>
        <strong>会话历史</strong>
        <small>{{ props.conversations.length }} 个会话</small>
      </div>
      <div class="history-header-actions">
        <div class="history-scope-tabs" role="tablist" aria-label="会话范围">
          <button
            type="button"
            :class="{ active: !props.includeArchived }"
            role="tab"
            :aria-selected="!props.includeArchived"
            @click="emit('scopeChange', false, props.query)"
          >
            最近
          </button>
          <button
            type="button"
            :class="{ active: props.includeArchived }"
            role="tab"
            :aria-selected="props.includeArchived"
            @click="emit('scopeChange', true, props.query)"
          >
            已归档
          </button>
        </div>
        <button type="button" title="关闭历史" @click="emit('close')"><CloseOutlined /></button>
      </div>
    </div>
    <label class="history-search">
      <SearchOutlined />
      <input
        type="search"
        placeholder="搜索会话标题"
        :value="props.query"
        @input="emit('queryChange', ($event.target as HTMLInputElement).value)"
      />
    </label>
    <div v-if="props.loading" class="history-empty">正在加载会话…</div>
    <div v-else-if="props.error" class="history-error">{{ props.error }}</div>
    <div v-else-if="!filteredConversations.length" class="history-empty">暂无历史会话</div>
    <div v-else class="history-list">
      <div
        v-for="conversation in filteredConversations"
        :key="conversation.id"
        class="history-item"
        :class="{ active: conversation.id === props.activeConversationId }"
        role="button"
        tabindex="0"
        @click="emit('select', conversation)"
        @keydown.enter.prevent="emit('select', conversation)"
      >
        <div class="history-item-main">
          <input
            v-if="renamingConversationId === conversation.id"
            ref="renameInput"
            v-model="renameDraft"
            class="history-rename-input"
            maxlength="80"
            @click.stop
            @keydown.enter.prevent="commitRename"
            @keydown.esc.prevent="renamingConversationId = null"
            @blur="commitRename"
          />
          <strong v-else>{{ conversation.title }}</strong>
          <small>{{ modeLabels[conversation.mode] ?? '智能问答' }} · {{ conversation.messageCount ?? 0 }} 条消息</small>
          <time :datetime="conversation.lastMessageAt ?? conversation.updatedAt" :title="formatConversationTimeFull(conversation)">
            {{ formatConversationTime(conversation) }}
          </time>
        </div>
        <div class="history-item-actions" @click.stop>
          <button type="button" title="重命名" @click="void beginRename(conversation)"><EditOutlined /></button>
          <button type="button" :title="conversation.status === 'archived' ? '恢复' : '归档'" @click="emit('archive', conversation)">
            <RollbackOutlined v-if="conversation.status === 'archived'" /><InboxOutlined v-else />
          </button>
        </div>
      </div>
    </div>
    <button type="button" class="history-new-button" @click="emit('newConversation')"><PlusOutlined /> 新建会话</button>
  </div>
</template>

<style scoped lang="scss">
.history-drawer {
  position: absolute;
  z-index: 12;
  inset: 53px 0 112px;
  display: flex;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
  padding: 13px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  background: var(--q-bg-surface);
  box-shadow: var(--q-shadow-md);
}
.history-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--q-border);
}
.history-header strong {
  display: block;
  color: var(--q-text-primary);
  font-size: 14px;
}
.history-header small {
  display: block;
  margin-top: 3px;
  color: var(--q-text-muted);
  font-size: 10px;
}
.history-header-actions {
  display: flex;
  align-items: center;
  gap: 5px;
}
.history-scope-tabs {
  display: flex;
  gap: 2px;
  padding: 2px;
  border: 1px solid var(--q-border);
  border-radius: 6px;
  background: var(--q-bg-surface-soft);
}
.history-scope-tabs button {
  width: auto;
  height: 22px;
  padding: 0 7px;
  color: var(--q-text-muted);
  font-size: 10px;
}
.history-scope-tabs button.active {
  color: var(--q-primary-hover);
  background: var(--q-control-bg);
  box-shadow: var(--q-shadow-sm);
}
.history-header button,
.history-item-actions button {
  display: grid;
  width: 25px;
  height: 25px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 5px;
  color: var(--q-text-secondary);
  background: transparent;
  cursor: pointer;
}
.history-header button:hover,
.history-item-actions button:hover {
  color: var(--q-text-primary);
  background: var(--q-control-hover);
}
.history-search {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 10px 0;
  padding: 6px 8px;
  border: 1px solid var(--q-border);
  border-radius: 6px;
  color: var(--q-text-muted);
  background: var(--q-control-bg);
}
.history-search:focus-within {
  border-color: var(--q-primary);
}
.history-search input {
  min-width: 0;
  flex: 1;
  border: 0;
  outline: 0;
  color: var(--q-text-primary);
  background: transparent;
  font: inherit;
  font-size: 11px;
}
.history-list {
  min-height: 0;
  flex: 1;
  overflow: auto;
}
.history-item {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 5px;
  padding: 8px;
  border: 1px solid transparent;
  border-radius: 7px;
  cursor: pointer;
}
.history-item:hover,
.history-item.active {
  border-color: var(--q-border);
  background: var(--q-control-hover);
}
.history-item-main {
  min-width: 0;
  flex: 1;
}
.history-item-main strong,
.history-item-main small {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.history-item-main strong {
  color: var(--q-text-primary);
  font-size: 11px;
  font-weight: 600;
}
.history-item-main small {
  margin-top: 4px;
  color: var(--q-text-muted);
  font-size: 10px;
}
.history-item-main time {
  display: block;
  margin-top: 3px;
  color: var(--q-text-muted);
  font-size: 10px;
}
.history-item-actions {
  display: flex;
  flex: 0 0 auto;
  gap: 1px;
}
.history-item-actions button {
  width: 22px;
  height: 22px;
  font-size: 11px;
}
.history-rename-input {
  width: 100%;
  box-sizing: border-box;
  padding: 3px 5px;
  border: 1px solid var(--q-primary);
  border-radius: 4px;
  outline: 0;
  color: var(--q-text-primary);
  background: var(--q-control-bg);
  font: inherit;
  font-size: 11px;
}
.history-empty,
.history-error {
  padding: 24px 8px;
  color: var(--q-text-secondary);
  font-size: 11px;
  text-align: center;
}
.history-error {
  color: var(--q-error);
}
.history-new-button {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  margin-top: 10px;
  padding: 8px;
  border: 1px solid var(--q-border);
  border-radius: 6px;
  color: var(--q-primary-hover);
  background: var(--q-control-bg);
  cursor: pointer;
  font-size: 11px;
}
.history-new-button:hover {
  border-color: var(--q-primary);
  background: var(--q-control-hover);
}
</style>
