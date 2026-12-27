<script setup lang="ts">
import { CheckCircleOutlined, CodeOutlined, LoadingOutlined } from '@ant-design/icons-vue'
import type { McpToolPayload } from '@/types'
defineProps<{ payload: McpToolPayload }>()
</script>

<template>
  <div class="mcp-card">
    <div class="mcp-head">
      <span class="mcp-icon"><CodeOutlined /></span>
      <div>
        <strong>{{ payload.server }}</strong
        ><small>Tool：{{ payload.tool }}</small>
      </div>
      <span v-if="payload.status === 'completed'" class="completed"><CheckCircleOutlined /> 已完成</span
      ><span v-else class="running"><LoadingOutlined /> 执行中</span>
    </div>
    <div class="mcp-input">
      <span>输入</span><code>{{ payload.input }}</code>
    </div>
    <div v-if="payload.output" class="mcp-output">
      <span>输出结果</span><strong>{{ payload.output }}</strong>
    </div>
  </div>
</template>

<style scoped lang="scss">
.mcp-card {
  margin: 0 0 14px 32px;
  padding: 12px;
  border: 1px solid var(--q-border-strong);
  border-radius: 8px;
  background: var(--q-bg-surface-soft);
}
.mcp-head {
  display: flex;
  align-items: center;
  gap: 9px;
}
.mcp-icon {
  display: grid;
  width: 29px;
  height: 29px;
  place-items: center;
  border-radius: 7px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.mcp-head div {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 3px;
}
.mcp-head strong {
  color: var(--q-text-primary);
  font-size: 12px;
}
.mcp-head small {
  color: var(--q-text-muted);
  font-size: 10px;
}
.completed {
  color: var(--q-success);
  font-size: 10px;
}
.running {
  color: var(--q-primary-hover);
  font-size: 10px;
}
.mcp-input,
.mcp-output {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-top: 11px;
  padding: 9px;
  border-radius: 5px;
  background: var(--q-bg-surface-raised);
  color: var(--q-text-muted);
  font-size: 10px;
}
.mcp-input code {
  color: var(--q-text-secondary);
}
.mcp-output strong {
  color: var(--q-success);
  font-weight: 500;
}
.mcp-actions {
  display: flex;
  gap: 6px;
  margin-top: 9px;
}
.mcp-actions .ant-btn {
  font-size: 10px;
}
</style>
