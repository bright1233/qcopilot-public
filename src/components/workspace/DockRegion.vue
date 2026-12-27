<script setup lang="ts">
import type { WorkspacePanelId, WorkspaceDockZone } from '@/stores/workspaceLayout'

defineProps<{
  zone: Exclude<WorkspaceDockZone, 'float'>
  panelIds: WorkspacePanelId[]
  activePanelId: WorkspacePanelId | null
}>()
const emit = defineEmits<{ select: [id: WorkspacePanelId] }>()
</script>

<template>
  <section v-if="panelIds.length" class="dock-region" :class="[`dock-region-${zone}`]">
    <nav v-if="panelIds.length > 1" class="dock-tabs" aria-label="停靠面板">
      <button v-for="id in panelIds" :key="id" type="button" :class="{ active: id === activePanelId }" @click="emit('select', id)">
        {{ id === 'resources' ? '资源' : id === 'workflow' ? '工作流' : '助手' }}
      </button>
    </nav>
    <div class="dock-region-body"><slot /></div>
  </section>
</template>

<style scoped lang="scss">
.dock-region {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1;
  flex-direction: column;
  overflow: hidden;
}
.dock-region-body {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1;
}
.dock-tabs {
  display: flex;
  min-height: 34px;
  align-items: stretch;
  gap: 2px;
  padding: 3px 5px 0;
  border: 1px solid var(--q-border);
  border-bottom: 0;
  border-radius: var(--q-panel-radius) var(--q-panel-radius) 0 0;
  background: var(--q-bg-surface-raised);
}
.dock-tabs button {
  min-width: 72px;
  padding: 0 12px;
  border: 0;
  border-bottom: 2px solid transparent;
  border-radius: 5px 5px 0 0;
  color: var(--q-text-secondary);
  background: transparent;
  cursor: pointer;
  font-size: 11px;
}
.dock-tabs button:hover {
  color: var(--q-text-primary);
  background: var(--q-control-hover);
}
.dock-tabs button.active {
  border-bottom-color: var(--q-primary);
  color: var(--q-primary-hover);
  background: var(--q-control-hover);
}
</style>
