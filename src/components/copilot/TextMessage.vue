<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ content: string; role: 'user' | 'assistant' | 'system'; createdAt: string }>()
type ContentPart = { type: 'text' | 'source'; value: string }
const escapeHtml = (value: string): string =>
  value.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#39;')

const formatInline = (value: string): string =>
  escapeHtml(value)
    .replace(/`([^`\n]+)`/gu, '<code>$1</code>')
    .replace(/\*\*([^*\n]+)\*\*/gu, '<strong>$1</strong>')
    .replace(/__([^_\n]+)__/gu, '<strong>$1</strong>')

const formatAssistantText = (value: string): string => {
  const lines = value.replaceAll('\r\n', '\n').split('\n')
  const output: string[] = []
  let inCode = false
  let codeLines: string[] = []
  for (const line of lines) {
    if (line.trim().startsWith('```')) {
      if (inCode) {
        output.push(`<pre class="md-code"><code>${codeLines.map(escapeHtml).join('\n')}</code></pre>`)
        codeLines = []
      }
      inCode = !inCode
      continue
    }
    if (inCode) {
      codeLines.push(line)
      continue
    }
    const trimmed = line.trim()
    if (!trimmed) {
      output.push('<div class="md-spacer"></div>')
      continue
    }
    const heading = /^(#{1,4})\s+(.+)$/u.exec(trimmed)
    if (heading) {
      const level = Math.min(4, heading[1].length)
      output.push(`<h${level} class="md-heading">${formatInline(heading[2])}</h${level}>`)
    } else if (/^[-*•]\s+/u.test(trimmed)) {
      output.push(`<div class="md-list-item"><span>•</span><div>${formatInline(trimmed.replace(/^[-*•]\s+/u, ''))}</div></div>`)
    } else if (/^\d+[.)]\s+/u.test(trimmed)) {
      const item = trimmed.replace(/^\d+[.)]\s+/u, '')
      output.push(
        `<div class="md-list-item"><span class="md-list-number">${trimmed.match(/^\d+/u)?.[0] ?? ''}.</span><div>${formatInline(item)}</div></div>`,
      )
    } else if (trimmed.startsWith('>')) {
      output.push(`<blockquote class="md-quote">${formatInline(trimmed.replace(/^>\s?/u, ''))}</blockquote>`)
    } else {
      output.push(`<p class="md-paragraph">${formatInline(line)}</p>`)
    }
  }
  if (inCode) output.push(`<pre class="md-code"><code>${codeLines.map(escapeHtml).join('\n')}</code></pre>`)
  return output.join('')
}

const contentParts = computed<ContentPart[]>(() => {
  const parts: ContentPart[] = []
  const matcher = /\(source_ref=([^)\n]+)\)/gu
  let lastIndex = 0
  let match: RegExpExecArray | null
  while ((match = matcher.exec(props.content))) {
    if (match.index > lastIndex) parts.push({ type: 'text', value: props.content.slice(lastIndex, match.index) })
    parts.push({ type: 'source', value: match[1] })
    lastIndex = match.index + match[0].length
  }
  if (lastIndex < props.content.length) parts.push({ type: 'text', value: props.content.slice(lastIndex) })
  return parts.length ? parts : [{ type: 'text', value: props.content }]
})
</script>

<template>
  <div class="message" :class="role">
    <div v-if="role === 'assistant'" class="assistant-avatar">Q</div>
    <div class="message-body">
      <div class="message-label">
        {{ role === 'user' ? '您' : 'QCopilot' }}
        <time>{{ new Date(createdAt).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) }}</time>
      </div>
      <div class="message-content">
        <template v-for="(part, index) in contentParts" :key="`${part.type}-${index}`">
          <span v-if="part.type === 'text'" :class="{ 'plain-text': role === 'user' }">
            <template v-if="role === 'user'">{{ part.value }}</template>
            <!-- The formatter escapes all model text before adding its own tags. -->
            <!-- eslint-disable-next-line vue/no-v-html -->
            <span v-else v-html="formatAssistantText(part.value)"></span>
          </span>
          <span v-else class="source-ref" :title="part.value">来源：{{ part.value }}</span>
        </template>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
.message {
  display: flex;
  gap: 8px;
  margin-bottom: 14px;
}
.message.user {
  justify-content: flex-end;
}
.assistant-avatar {
  display: grid;
  flex: 0 0 24px;
  width: 24px;
  height: 24px;
  place-items: center;
  border: 1px solid #4a9bf6;
  border-radius: 8px;
  color: var(--q-text-inverse);
  background: #68c5ef;
  font-size: 11px;
  font-weight: 800;
}
.message-body {
  min-width: 0;
  max-width: 92%;
}
.message.user .message-body {
  max-width: 88%;
}
.message-label {
  margin-bottom: 5px;
  color: var(--q-text-secondary);
  font-size: 11px;
}
.message.user .message-label {
  text-align: right;
}
time {
  margin-left: 8px;
  color: var(--q-text-muted);
}
.message-content {
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface-soft);
  line-height: 1.7;
  overflow-wrap: anywhere;
  word-break: break-word;
  white-space: normal;
}
.plain-text {
  white-space: pre-wrap;
}
.message-content :deep(.md-paragraph) {
  margin: 0 0 8px;
}
.message-content :deep(.md-paragraph:last-child) {
  margin-bottom: 0;
}
.message-content :deep(.md-heading) {
  margin: 0 0 7px;
  color: var(--q-text-primary);
  font-size: 13px;
  line-height: 1.45;
}
.message-content :deep(.md-spacer) {
  height: 4px;
}
.message-content :deep(.md-list-item) {
  display: flex;
  gap: 7px;
  margin: 4px 0;
  padding-left: 2px;
}
.message-content :deep(.md-list-item > span) {
  flex: 0 0 auto;
  color: var(--q-primary-hover);
}
.message-content :deep(.md-list-number) {
  min-width: 17px;
}
.message-content :deep(.md-quote) {
  margin: 7px 0;
  padding: 5px 8px;
  border-left: 3px solid var(--q-primary);
  color: var(--q-text-secondary);
  background: var(--q-control-bg);
}
.message-content :deep(.md-code) {
  margin: 7px 0;
  padding: 8px;
  overflow: auto;
  border-radius: 5px;
  color: var(--q-text-on-primary);
  background: #1e293b;
  font:
    11px/1.5 ui-monospace,
    SFMono-Regular,
    Consolas,
    monospace;
  white-space: pre;
}
.message-content :deep(code) {
  padding: 1px 4px;
  border-radius: 3px;
  background: var(--q-control-bg);
  font:
    0.92em ui-monospace,
    SFMono-Regular,
    Consolas,
    monospace;
}
.message-content :deep(.md-code code) {
  padding: 0;
  background: transparent;
}
.source-ref {
  display: inline-block;
  max-width: 100%;
  margin-top: 6px;
  padding: 2px 6px;
  overflow: hidden;
  border: 1px solid var(--q-border);
  border-radius: 4px;
  color: var(--q-text-secondary);
  background: var(--q-control-bg);
  font-size: 10px;
  line-height: 1.4;
  text-overflow: ellipsis;
  vertical-align: middle;
  white-space: nowrap;
}
.message.user .message-content {
  border-color: rgba(47, 128, 237, 0.48);
  color: var(--q-text-on-primary);
  background: linear-gradient(135deg, #215cae, #174886);
}
</style>
