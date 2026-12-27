<script setup lang="ts">
import FloatingPanel from './FloatingPanel.vue'
import ResourceCenterPanel from './ResourceCenterPanel.vue'
import QCopilotPanel from '@/components/copilot/QCopilotPanel.vue'
import EmbeddedWorkflowPanel from '@/components/workflow/EmbeddedWorkflowPanel.vue'
import type { WorkspaceDockIntent, WorkspacePanelState } from '@/stores/workspaceLayout'

const props = defineProps<{
  panel: WorkspacePanelState
  projectId: string
  docked?: boolean
}>()
const emit = defineEmits<{
  activate: []
  move: [value: { x: number; y: number }]
  resize: [value: { x?: number; y?: number; width: number; height: number }]
  dockPreview: [value: WorkspaceDockIntent | null]
  dock: [value: WorkspaceDockIntent]
  undock: [value: { x: number; y: number; width: number; height: number }]
  minimize: []
  maximize: []
  close: []
  reset: []
  fullscreen: []
}>()

const title = props.panel.id === 'resources' ? '数据与算法资源' : props.panel.id === 'workflow' ? '工作流' : 'QCopilot'
const icon = props.panel.id === 'resources' ? '▦' : props.panel.id === 'workflow' ? '⌘' : '▣'
</script>

<template>
  <FloatingPanel
    v-bind="panel"
    :title="title"
    :icon="icon"
    :docked="docked"
    :min-width="panel.id === 'resources' ? 250 : panel.id === 'workflow' ? 420 : 340"
    @activate="emit('activate')"
    @move="emit('move', $event)"
    @resize="emit('resize', $event)"
    @dock-preview="emit('dockPreview', $event)"
    @dock="emit('dock', $event)"
    @undock="emit('undock', $event)"
    @minimize="emit('minimize')"
    @maximize="emit('maximize')"
    @close="emit('close')"
    @reset="emit('reset')"
  >
    <ResourceCenterPanel v-if="panel.id === 'resources'" :project-id="projectId" />
    <EmbeddedWorkflowPanel
      v-else-if="panel.id === 'workflow'"
      :project-id="projectId"
      @close="emit('close')"
      @fullscreen="emit('fullscreen')"
    />
    <QCopilotPanel v-else :key="projectId" embedded />
  </FloatingPanel>
</template>
