<script setup lang="ts">
import { computed } from 'vue'
import { DownOutlined } from '@ant-design/icons-vue'
import { modeLabels, useCopilotStore } from '@/stores/copilot'
import type { CopilotMode } from '@/types'

const props = withDefaults(defineProps<{ compact?: boolean }>(), { compact: false })
const copilotStore = useCopilotStore()
const modeOptions = Object.entries(modeLabels) as Array<[CopilotMode, string]>
const currentLabel = computed(() => modeLabels[copilotStore.mode])
</script>

<template>
  <a-dropdown placement="bottomRight" :trigger="['click']">
    <button class="mode-trigger" :class="{ compact: props.compact }" type="button">
      <span>{{ currentLabel }}</span
      ><DownOutlined />
    </button>
    <template #overlay>
      <a-menu class="mode-menu">
        <a-menu-item
          v-for="[mode, label] in modeOptions"
          :key="mode"
          :class="{ selected: copilotStore.mode === mode }"
          @click="copilotStore.setMode(mode)"
        >
          <span class="mode-dot" />{{ label }}
        </a-menu-item>
      </a-menu>
    </template>
  </a-dropdown>
</template>

<style scoped lang="scss">
.mode-trigger {
  display: flex;
  min-width: 108px;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 8px 10px;
  border: 1px solid var(--q-border);
  border-radius: 6px;
  color: var(--q-text-primary);
  background: var(--q-control-bg);
  cursor: pointer;
}
.mode-trigger:hover {
  border-color: var(--q-primary);
}
.mode-trigger.compact {
  min-width: 92px;
  gap: 7px;
  padding: 5px 8px;
  font-size: 11px;
}
.mode-trigger :deep(.anticon) {
  color: var(--q-text-secondary);
  font-size: 10px;
}
.mode-menu {
  min-width: 150px;
  padding: 4px;
}
.mode-menu :deep(.ant-dropdown-menu-item) {
  display: flex;
  align-items: center;
  gap: 8px;
}
.mode-menu :deep(.ant-dropdown-menu-item-selected),
.mode-menu :deep(.selected) {
  color: var(--q-text-primary);
  background: var(--q-control-hover);
}
.mode-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--q-primary-hover);
}
</style>
