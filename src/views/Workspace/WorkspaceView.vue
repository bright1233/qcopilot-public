<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import MapViewer from '@/components/map/MapViewer.vue'
import DockRegion from '@/components/workspace/DockRegion.vue'
import DockSplitter from '@/components/workspace/DockSplitter.vue'
import WorkspacePanel from '@/components/workspace/WorkspacePanel.vue'
import { useProjectStore } from '@/stores/project'
import { useLayerStore } from '@/stores/layer'
import { useAuthStore } from '@/stores/auth'
import { useWorkspaceLayoutStore, type WorkspaceDockIntent, type WorkspaceDockZone, type WorkspacePanelId } from '@/stores/workspaceLayout'
import { useWorkflowWorkbenchStore } from '@/stores/workflowWorkbench'

const route = useRoute()
const router = useRouter()
const projectStore = useProjectStore()
const layerStore = useLayerStore()
const authStore = useAuthStore()
const layout = useWorkspaceLayoutStore()
const workbench = useWorkflowWorkbenchStore()
let projectLoadVersion = 0
const supportsDocking = ref(typeof window === 'undefined' || window.innerWidth >= 1024)
const viewportWidth = ref(typeof window === 'undefined' ? 1920 : window.innerWidth)
const viewportHeight = ref(typeof window === 'undefined' ? 1080 : window.innerHeight)
const dockPreview = ref<WorkspaceDockIntent | null>(null)
type DockRegionZone = Exclude<WorkspaceDockZone, 'float'>

const loadProject = async (): Promise<void> => {
  const version = ++projectLoadVersion
  const projectId = String(route.params.projectId)
  await projectStore.setCurrentProject(projectId)
  if (version !== projectLoadVersion) return
  workbench.setProjectContext(projectId)
  await layerStore.load(projectId)
  layout.load(projectId, String(authStore.user?.id ?? ''))
}
const panel = (id: WorkspacePanelId) => layout.panels[id]
const visiblePanelIds = computed(() =>
  (Object.values(layout.panels) as Array<(typeof layout.panels)[WorkspacePanelId]>)
    .filter((item) => item.mode !== 'closed' && item.mode !== 'minimized')
    .map((item) => item.id),
)
const panelsFor = (zone: DockRegionZone): WorkspacePanelId[] => (supportsDocking.value ? layout.dockedPanels[zone] : [])
const activeFor = (zone: DockRegionZone, ids: WorkspacePanelId[]): WorkspacePanelId | null => {
  const active = layout.activeDockPanels[zone]
  return active && ids.includes(active) ? active : (ids[0] ?? null)
}
const floatingPanelIds = computed(() => (supportsDocking.value ? layout.floatingPanels : visiblePanelIds.value))
const shellStyle = computed(() => ({
  '--dock-left-size': `${supportsDocking.value && layout.dockedPanels.left.length ? layout.dockSizes.left : 0}px`,
  '--dock-right-size': `${supportsDocking.value && layout.dockedPanels.right.length ? layout.dockSizes.right : 0}px`,
  '--dock-top-size': `${supportsDocking.value && layout.dockedPanels.top.length ? layout.dockSizes.top : 0}px`,
  '--dock-bottom-size': `${supportsDocking.value && layout.dockedPanels.bottom.length ? layout.dockSizes.bottom : 0}px`,
}))
const mapAreaRect = (): DOMRect | null => document.querySelector('.workspace-map-area')?.getBoundingClientRect() ?? null
const focusWorkflowPanel = (): void => {
  const rect = mapAreaRect()
  const availableWidth = rect?.width ?? window.innerWidth
  const availableHeight = rect?.height ?? window.innerHeight
  const width = Math.min(820, Math.max(420, Math.round(availableWidth * 0.58)))
  const height = Math.min(650, Math.max(360, Math.round(availableHeight * 0.72)))
  layout.setPanel({
    id: 'workflow',
    x: Math.max(12, Math.round((availableWidth - width) / 2)),
    y: Math.max(12, Math.round((availableHeight - height) / 2)),
    width,
    height,
    mode: 'normal',
    docked: false,
    dockZone: 'float',
  })
}
const updatePanel = (id: WorkspacePanelId, value: Partial<{ x: number; y: number; width: number; height: number }>): void => {
  const current = panel(id)
  const next = { ...current, ...value }
  const rect = mapAreaRect()
  const containerWidth = rect ? Math.max(240, rect.width - 8) : window.innerWidth - 24
  const containerHeight = rect ? Math.max(220, rect.height - 8) : window.innerHeight - 24
  const minWidth = id === 'resources' ? 250 : id === 'workflow' ? 420 : 340
  const maxWidth = id === 'workflow' ? Math.min(containerWidth, Math.max(minWidth, Math.round(containerWidth * 0.78))) : containerWidth
  const maxHeight = id === 'workflow' ? Math.min(containerHeight, Math.max(360, Math.round(containerHeight * 0.84))) : containerHeight
  next.width = Math.max(minWidth, Math.min(next.width, maxWidth))
  next.height = Math.max(id === 'workflow' ? 360 : 220, Math.min(next.height, maxHeight))
  next.x = Math.max(4, Math.min(next.x, Math.max(4, containerWidth - next.width)))
  next.y = Math.max(4, Math.min(next.y, Math.max(4, containerHeight - next.height)))
  layout.setPanel(next)
}
const openPanel = (id: WorkspacePanelId): void => {
  layout.open(id)
  if (id === 'workflow') focusWorkflowPanel()
}
const activatePanel = (id: WorkspacePanelId): void => layout.bringToFront(id)
const closePanel = (id: WorkspacePanelId): void => layout.close(id)
const openFullscreenWorkflow = (): void => {
  const handoffKey = `workflow-handoff-${Date.now()}`
  sessionStorage.setItem(
    handoffKey,
    JSON.stringify({
      draftId: workbench.draftId,
      workflowId: workbench.workflowId,
      revision: workbench.revision,
      definition: workbench.buildDefinition(),
    }),
  )
  const query = { returnTo: route.fullPath, handoff: handoffKey }
  if (workbench.workflowId) void router.push({ path: `/workflows/${workbench.workflowId}/edit`, query })
  else void router.push({ path: '/workflows/create', query })
}
const selectDockPanel = (zone: DockRegionZone, id: WorkspacePanelId): void => layout.setActiveDockPanel(zone, id)
const onDockPreview = (value: WorkspaceDockIntent | null): void => {
  dockPreview.value = value
}
const onDock = (id: WorkspacePanelId, intent: WorkspaceDockIntent): void => {
  layout.dock(id, intent.zone, intent.targetId)
  dockPreview.value = null
}
const onUndock = (id: WorkspacePanelId, rect: { x: number; y: number; width: number; height: number }): void => layout.undock(id, rect)
const onDockSize = (zone: Exclude<WorkspaceDockZone, 'float'>, size: number): void => layout.setDockSize(zone, size)
const onResize = (): void => {
  viewportWidth.value = window.innerWidth
  viewportHeight.value = window.innerHeight
  supportsDocking.value = window.innerWidth >= 1024
  layout.normalize(window.innerWidth, window.innerHeight)
}

onMounted(() => {
  void loadProject()
  window.addEventListener('resize', onResize)
})
watch(
  () => route.params.projectId,
  () => void loadProject(),
)
onBeforeUnmount(() => window.removeEventListener('resize', onResize))
</script>

<template>
  <AppLayout>
    <div class="workspace-map-shell" :class="{ 'docking-enabled': supportsDocking }" :style="shellStyle">
      <DockRegion
        v-if="panelsFor('top').length"
        zone="top"
        :panel-ids="panelsFor('top')"
        :active-panel-id="activeFor('top', panelsFor('top'))"
        @select="selectDockPanel('top', $event)"
      >
        <WorkspacePanel
          v-for="id in panelsFor('top')"
          :key="id"
          v-show="id === activeFor('top', panelsFor('top'))"
          :panel="panel(id)"
          :project-id="String(route.params.projectId)"
          docked
          @activate="activatePanel(id)"
          @move="updatePanel(id, $event)"
          @resize="updatePanel(id, $event)"
          @dock-preview="onDockPreview"
          @dock="onDock(id, $event)"
          @undock="onUndock(id, $event)"
          @minimize="layout.minimize(id)"
          @maximize="layout.maximize(id)"
          @close="closePanel(id)"
          @reset="layout.reset"
          @fullscreen="openFullscreenWorkflow"
        />
      </DockRegion>
      <DockSplitter
        v-if="panelsFor('top').length"
        zone="top"
        :size="layout.dockSizes.top"
        :min="180"
        :max="Math.max(180, viewportHeight - 300)"
        @update="onDockSize('top', $event)"
      />
      <div class="workspace-main-row">
        <DockRegion
          v-if="panelsFor('left').length"
          zone="left"
          :panel-ids="panelsFor('left')"
          :active-panel-id="activeFor('left', panelsFor('left'))"
          @select="selectDockPanel('left', $event)"
        >
          <WorkspacePanel
            v-for="id in panelsFor('left')"
            :key="id"
            v-show="id === activeFor('left', panelsFor('left'))"
            :panel="panel(id)"
            :project-id="String(route.params.projectId)"
            docked
            @activate="activatePanel(id)"
            @move="updatePanel(id, $event)"
            @resize="updatePanel(id, $event)"
            @dock-preview="onDockPreview"
            @dock="onDock(id, $event)"
            @undock="onUndock(id, $event)"
            @minimize="layout.minimize(id)"
            @maximize="layout.maximize(id)"
            @close="closePanel(id)"
            @reset="layout.reset"
            @fullscreen="openFullscreenWorkflow"
          />
        </DockRegion>
        <DockSplitter
          v-if="panelsFor('left').length"
          zone="left"
          :size="layout.dockSizes.left"
          :min="240"
          :max="Math.max(240, viewportWidth - layout.dockSizes.right - 540)"
          @update="onDockSize('left', $event)"
        />
        <div class="workspace-map-area">
          <MapViewer />
          <WorkspacePanel
            v-for="id in floatingPanelIds"
            :key="id"
            :panel="panel(id)"
            :project-id="String(route.params.projectId)"
            :docked="false"
            @activate="activatePanel(id)"
            @move="updatePanel(id, $event)"
            @resize="updatePanel(id, $event)"
            @dock-preview="onDockPreview"
            @dock="onDock(id, $event)"
            @undock="onUndock(id, $event)"
            @minimize="layout.minimize(id)"
            @maximize="layout.maximize(id)"
            @close="closePanel(id)"
            @reset="layout.reset"
            @fullscreen="openFullscreenWorkflow"
          />
          <div class="workspace-map-actions">
            <template v-for="id in ['resources', 'workflow', 'copilot'] as WorkspacePanelId[]" :key="id"
              ><button v-if="panel(id).mode === 'closed' || panel(id).mode === 'minimized'" type="button" @click="openPanel(id)">
                {{ id === 'resources' ? '资源' : id === 'workflow' ? '工作流' : '助手' }}
              </button></template
            >
            <button type="button" title="恢复默认布局" @click="layout.reset">恢复布局</button>
          </div>
        </div>
        <DockSplitter
          v-if="panelsFor('right').length"
          zone="right"
          :size="layout.dockSizes.right"
          :min="320"
          :max="Math.max(320, viewportWidth - layout.dockSizes.left - 540)"
          @update="onDockSize('right', $event)"
        />
        <DockRegion
          v-if="panelsFor('right').length"
          zone="right"
          :panel-ids="panelsFor('right')"
          :active-panel-id="activeFor('right', panelsFor('right'))"
          @select="selectDockPanel('right', $event)"
        >
          <WorkspacePanel
            v-for="id in panelsFor('right')"
            :key="id"
            v-show="id === activeFor('right', panelsFor('right'))"
            :panel="panel(id)"
            :project-id="String(route.params.projectId)"
            docked
            @activate="activatePanel(id)"
            @move="updatePanel(id, $event)"
            @resize="updatePanel(id, $event)"
            @dock-preview="onDockPreview"
            @dock="onDock(id, $event)"
            @undock="onUndock(id, $event)"
            @minimize="layout.minimize(id)"
            @maximize="layout.maximize(id)"
            @close="closePanel(id)"
            @reset="layout.reset"
            @fullscreen="openFullscreenWorkflow"
          />
        </DockRegion>
      </div>
      <DockSplitter
        v-if="panelsFor('bottom').length"
        zone="bottom"
        :size="layout.dockSizes.bottom"
        :min="180"
        :max="Math.max(180, viewportHeight - 300)"
        @update="onDockSize('bottom', $event)"
      />
      <DockRegion
        v-if="panelsFor('bottom').length"
        zone="bottom"
        :panel-ids="panelsFor('bottom')"
        :active-panel-id="activeFor('bottom', panelsFor('bottom'))"
        @select="selectDockPanel('bottom', $event)"
      >
        <WorkspacePanel
          v-for="id in panelsFor('bottom')"
          :key="id"
          v-show="id === activeFor('bottom', panelsFor('bottom'))"
          :panel="panel(id)"
          :project-id="String(route.params.projectId)"
          docked
          @activate="activatePanel(id)"
          @move="updatePanel(id, $event)"
          @resize="updatePanel(id, $event)"
          @dock-preview="onDockPreview"
          @dock="onDock(id, $event)"
          @undock="onUndock(id, $event)"
          @minimize="layout.minimize(id)"
          @maximize="layout.maximize(id)"
          @close="closePanel(id)"
          @reset="layout.reset"
          @fullscreen="openFullscreenWorkflow"
        />
      </DockRegion>
      <div v-if="dockPreview" class="workspace-dock-overlay" aria-hidden="true">
        <div class="dock-preview-zone" :class="[`preview-${dockPreview.zone}`, { tab: dockPreview.kind === 'tab' }]" />
        <span class="dock-preview-label">{{ dockPreview.label }}</span>
      </div>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.workspace-map-shell {
  position: relative;
  display: flex;
  width: 100%;
  height: 100%;
  min-height: 0;
  flex-direction: column;
  overflow: hidden;
  gap: 0;
  background: var(--q-bg-canvas);
}
.workspace-main-row {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1;
}
.workspace-map-area {
  position: relative;
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1;
}
.workspace-map-area :deep(.map-frame) {
  min-width: 0;
  min-height: 0;
  flex: 1;
  border: 1px solid var(--q-border);
  border-radius: var(--q-panel-radius);
}
.workspace-main-row > .dock-region-left {
  width: var(--dock-left-size);
  flex: 0 0 var(--dock-left-size);
}
.workspace-main-row > .dock-region-right {
  width: var(--dock-right-size);
  flex: 0 0 var(--dock-right-size);
}
.workspace-map-shell > .dock-region-top {
  height: var(--dock-top-size);
  flex: 0 0 var(--dock-top-size);
}
.workspace-map-shell > .dock-region-bottom {
  height: var(--dock-bottom-size);
  flex: 0 0 var(--dock-bottom-size);
}
.workspace-map-shell > :deep(.dock-splitter-top),
.workspace-map-shell > :deep(.dock-splitter-bottom) {
  flex: 0 0 8px;
}
.workspace-main-row > :deep(.dock-splitter-left),
.workspace-main-row > :deep(.dock-splitter-right) {
  flex: 0 0 8px;
}
.workspace-map-shell:not(.docking-enabled) .workspace-map-area {
  width: 100%;
}
.workspace-dock-overlay {
  position: absolute;
  z-index: 200;
  inset: 0;
  pointer-events: none;
}
.dock-preview-zone {
  position: absolute;
  border: 2px dashed var(--q-primary);
  border-radius: var(--q-panel-radius);
  background: color-mix(in srgb, var(--q-primary) 16%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--q-primary) 24%, transparent);
}
.dock-preview-zone.preview-left {
  top: 10px;
  bottom: 10px;
  left: 10px;
  width: min(30%, 360px);
}
.dock-preview-zone.preview-right {
  top: 10px;
  right: 10px;
  bottom: 10px;
  width: min(30%, 420px);
}
.dock-preview-zone.preview-top {
  top: 10px;
  right: 10px;
  left: 10px;
  height: min(30%, 260px);
}
.dock-preview-zone.preview-bottom {
  right: 10px;
  bottom: 10px;
  left: 10px;
  height: min(30%, 260px);
}
.dock-preview-zone.tab {
  border-style: solid;
  background: color-mix(in srgb, var(--q-primary) 22%, transparent);
}
.dock-preview-label {
  position: absolute;
  top: 50%;
  left: 50%;
  padding: 7px 12px;
  border: 1px solid var(--q-primary);
  border-radius: 6px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface-raised);
  box-shadow: var(--q-shadow-md);
  font-size: 11px;
  transform: translate(-50%, -50%);
}
.workspace-map-actions {
  position: absolute;
  right: 14px;
  bottom: calc(var(--dock-bottom-size) + 48px);
  z-index: 20;
  display: flex;
  max-width: calc(100% - 28px);
  flex-wrap: wrap;
  gap: 5px;
}
.workspace-map-actions button {
  max-width: 140px;
  overflow: hidden;
  padding: 6px 9px;
  border: 1px solid var(--q-border-strong);
  border-radius: 6px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface-raised);
  box-shadow: var(--q-shadow-sm);
  cursor: pointer;
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.workspace-map-actions button:hover {
  border-color: var(--q-primary);
  color: var(--q-primary-hover);
}
@media (max-width: 1023px) {
  .workspace-main-row {
    min-width: 0;
  }
  .workspace-map-area :deep(.map-frame) {
    border-radius: 0;
  }
}
</style>
