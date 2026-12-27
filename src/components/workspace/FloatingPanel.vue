<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { FullscreenExitOutlined, FullscreenOutlined, MinusOutlined, ReloadOutlined, CloseOutlined } from '@ant-design/icons-vue'
import type { WorkspaceDockIntent, WorkspaceDockZone, WorkspacePanelId, WorkspacePanelMode } from '@/stores/workspaceLayout'

const props = defineProps<{
  id: WorkspacePanelId
  title: string
  icon?: string
  x: number
  y: number
  width: number
  height: number
  zIndex: number
  mode: WorkspacePanelMode
  docked?: boolean
  dockZone?: WorkspaceDockZone
  minWidth?: number
  minHeight?: number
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
}>()

type DragState = { startX: number; startY: number; x: number; y: number; moved: boolean; docked: boolean }
type ResizeEdge = 'left' | 'right' | 'top' | 'bottom' | 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right'
type ResizeState = { startX: number; startY: number; x: number; y: number; width: number; height: number; edge: ResizeEdge }

const dragging = ref<DragState | null>(null)
const resizing = ref<ResizeState | null>(null)
const dockPreview = ref<WorkspaceDockIntent | null>(null)
const style = computed(() =>
  props.mode === 'maximized' || props.docked
    ? { zIndex: props.zIndex }
    : { zIndex: props.zIndex, left: `${props.x}px`, top: `${props.y}px`, width: `${props.width}px`, height: `${props.height}px` },
)

const shellElement = (): HTMLElement | null => document.querySelector('.workspace-map-shell')
const rootElement = (): HTMLElement | null => document.querySelector(`[data-panel-id="${props.id}"]`)
const localRect = (): { x: number; y: number; width: number; height: number } => {
  const root = rootElement()
  const shell = shellElement()
  const rect = root?.getBoundingClientRect()
  const shellRect = shell?.getBoundingClientRect()
  return {
    x: rect && shellRect ? rect.left - shellRect.left : props.x,
    y: rect && shellRect ? rect.top - shellRect.top : props.y,
    width: rect?.width ?? props.width,
    height: rect?.height ?? props.height,
  }
}
const dockLabel = (zone: WorkspaceDockIntent['zone'], kind: WorkspaceDockIntent['kind']): string => {
  if (kind === 'tab') return '合并为标签页'
  return zone === 'left' ? '停靠到左侧' : zone === 'right' ? '停靠到右侧' : zone === 'top' ? '停靠到顶部' : '停靠到底部'
}
const getDockIntent = (event: PointerEvent): WorkspaceDockIntent | null => {
  const shell = shellElement()
  if (!shell) return null
  const shellRect = shell.getBoundingClientRect()
  const margin = 42
  const x = event.clientX
  const y = event.clientY
  if (x <= shellRect.left + margin) return { zone: 'left', kind: 'edge', label: dockLabel('left', 'edge') }
  if (x >= shellRect.right - margin) return { zone: 'right', kind: 'edge', label: dockLabel('right', 'edge') }
  if (y <= shellRect.top + margin) return { zone: 'top', kind: 'edge', label: dockLabel('top', 'edge') }
  if (y >= shellRect.bottom - margin) return { zone: 'bottom', kind: 'edge', label: dockLabel('bottom', 'edge') }

  const targets = Array.from(shell.querySelectorAll<HTMLElement>('.floating-panel[data-panel-id]')).filter(
    (target) => target.dataset.panelId !== props.id,
  )
  for (const target of targets) {
    const rect = target.getBoundingClientRect()
    if (x < rect.left || x > rect.right || y < rect.top || y > rect.bottom) continue
    const nx = (x - rect.left) / Math.max(rect.width, 1)
    const ny = (y - rect.top) / Math.max(rect.height, 1)
    const targetZone = target.dataset.dockZone as WorkspaceDockIntent['zone'] | undefined
    if (nx > 0.3 && nx < 0.7 && ny > 0.3 && ny < 0.7) {
      const fallbackZone = rect.left + rect.width / 2 < shellRect.left + shellRect.width / 2 ? 'left' : 'right'
      const zone = targetZone ?? fallbackZone
      return { zone, kind: 'tab', targetId: target.dataset.panelId as WorkspacePanelId, label: dockLabel(zone, 'tab') }
    }
    const zone: WorkspaceDockIntent['zone'] = nx <= 0.3 ? 'left' : nx >= 0.7 ? 'right' : ny <= 0.3 ? 'top' : 'bottom'
    return { zone, kind: 'split', targetId: target.dataset.panelId as WorkspacePanelId, label: dockLabel(zone, 'split') }
  }
  return null
}
const setPreview = (value: WorkspaceDockIntent | null): void => {
  const previous = dockPreview.value
  if (previous?.zone === value?.zone && previous?.kind === value?.kind && previous?.targetId === value?.targetId) return
  dockPreview.value = value
  emit('dockPreview', value)
}
const onPointerMove = (event: PointerEvent): void => {
  if (dragging.value) {
    const state = dragging.value
    const deltaX = event.clientX - state.startX
    const deltaY = event.clientY - state.startY
    if (!state.moved && Math.hypot(deltaX, deltaY) < 4) return
    if (!state.moved) {
      state.moved = true
      if (state.docked) {
        state.docked = false
        const rect = localRect()
        state.x = rect.x
        state.y = rect.y
        emit('undock', rect)
      }
    }
    setPreview(getDockIntent(event))
    emit('move', { x: state.x + deltaX, y: state.y + deltaY })
  }
  if (resizing.value) {
    const state = resizing.value
    const dx = event.clientX - state.startX
    const dy = event.clientY - state.startY
    const left = state.edge.includes('left')
    const top = state.edge.includes('top')
    const width = Math.max(props.minWidth ?? 240, state.width + (left ? -dx : state.edge.includes('right') ? dx : 0))
    const height = Math.max(props.minHeight ?? 220, state.height + (top ? -dy : state.edge.includes('bottom') ? dy : 0))
    emit('resize', { x: left ? state.x + state.width - width : state.x, y: top ? state.y + state.height - height : state.y, width, height })
  }
}
const finishPointer = (): void => {
  if (dragging.value?.moved && dockPreview.value) emit('dock', dockPreview.value)
  setPreview(null)
  dragging.value = null
  resizing.value = null
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', finishPointer)
}
const startDrag = (event: PointerEvent): void => {
  if ((event.target as HTMLElement).closest('button')) return
  emit('activate')
  dragging.value = { startX: event.clientX, startY: event.clientY, x: props.x, y: props.y, moved: false, docked: Boolean(props.docked) }
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', finishPointer)
}
const startResize = (event: PointerEvent, edge: ResizeEdge): void => {
  if (props.docked || props.mode === 'maximized') return
  event.preventDefault()
  event.stopPropagation()
  emit('activate')
  resizing.value = { startX: event.clientX, startY: event.clientY, x: props.x, y: props.y, width: props.width, height: props.height, edge }
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', finishPointer)
}
onBeforeUnmount(finishPointer)
</script>

<template>
  <section
    v-if="mode !== 'closed' && mode !== 'minimized'"
    class="floating-panel"
    :class="{ maximized: mode === 'maximized', docked, [`panel-${id}`]: true }"
    :data-panel-id="id"
    :data-dock-zone="dockZone ?? 'float'"
    :style="style"
    @pointerdown="emit('activate')"
  >
    <header class="floating-panel-header" @pointerdown="startDrag">
      <div class="floating-panel-title">
        <span v-if="icon" class="floating-panel-icon">{{ icon }}</span
        ><strong>{{ title }}</strong>
      </div>
      <div class="floating-panel-actions">
        <button type="button" title="重置窗口" @click="emit('reset')"><ReloadOutlined /></button>
        <button type="button" title="最小化" @click="emit('minimize')"><MinusOutlined /></button>
        <button type="button" :title="mode === 'maximized' ? '恢复窗口' : '最大化'" @click="emit('maximize')">
          <FullscreenExitOutlined v-if="mode === 'maximized'" /><FullscreenOutlined v-else />
        </button>
        <button type="button" title="关闭" @click="emit('close')"><CloseOutlined /></button>
      </div>
    </header>
    <div class="floating-panel-body"><slot /></div>
    <template v-if="mode !== 'maximized' && !docked">
      <span class="floating-panel-resize resize-left" @pointerdown="startResize($event, 'left')" />
      <span class="floating-panel-resize resize-right" @pointerdown="startResize($event, 'right')" />
      <span class="floating-panel-resize resize-top" @pointerdown="startResize($event, 'top')" />
      <span class="floating-panel-resize resize-bottom" @pointerdown="startResize($event, 'bottom')" />
      <span class="floating-panel-resize resize-top-left" @pointerdown="startResize($event, 'top-left')" />
      <span class="floating-panel-resize resize-top-right" @pointerdown="startResize($event, 'top-right')" />
      <span class="floating-panel-resize resize-bottom-left" @pointerdown="startResize($event, 'bottom-left')" />
      <span class="floating-panel-resize resize-bottom-right" @pointerdown="startResize($event, 'bottom-right')" />
    </template>
  </section>
</template>

<style scoped lang="scss">
.floating-panel {
  position: absolute;
  display: flex;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--q-border-strong);
  border-radius: var(--q-panel-radius, 10px);
  background: color-mix(in srgb, var(--q-bg-surface) 96%, transparent);
  box-shadow: var(--q-shadow-lg);
  backdrop-filter: blur(12px);
}
.floating-panel.docked {
  position: relative;
  width: auto !important;
  height: auto !important;
  inset: auto !important;
  border-color: var(--q-border);
  box-shadow: var(--q-shadow-md);
  backdrop-filter: none;
}
.floating-panel.maximized {
  inset: 12px;
}
.floating-panel-header {
  display: flex;
  min-height: var(--q-panel-header-height, 44px);
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 10px 0 12px;
  border-bottom: 1px solid var(--q-border);
  color: var(--q-text-primary);
  background: var(--q-bg-surface-raised);
  cursor: grab;
  user-select: none;
  touch-action: none;
}
.floating-panel-header:active {
  cursor: grabbing;
}
.floating-panel-title {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 8px;
}
.floating-panel-title strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 14px;
}
.floating-panel-icon {
  color: var(--q-primary-hover);
  font-size: 16px;
}
.floating-panel-actions {
  display: flex;
  flex: 0 0 auto;
  gap: 2px;
}
.floating-panel-actions button {
  display: grid;
  width: 26px;
  height: 26px;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: 5px;
  color: var(--q-text-secondary);
  background: transparent;
  cursor: pointer;
}
.floating-panel-actions button:hover {
  color: var(--q-primary-hover);
  background: var(--q-control-hover);
}
.floating-panel-body {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1;
  overflow: hidden;
}
.floating-panel-resize {
  position: absolute;
  z-index: 2;
  display: block;
  touch-action: none;
}
.resize-left,
.resize-right {
  top: 12px;
  bottom: 12px;
  width: 7px;
  cursor: ew-resize;
}
.resize-left {
  left: -3px;
}
.resize-right {
  right: -3px;
}
.resize-top,
.resize-bottom {
  right: 12px;
  left: 12px;
  height: 7px;
  cursor: ns-resize;
}
.resize-top {
  top: -3px;
}
.resize-bottom {
  bottom: -3px;
}
.resize-top-left,
.resize-top-right,
.resize-bottom-left,
.resize-bottom-right {
  width: 14px;
  height: 14px;
}
.resize-top-left {
  top: -3px;
  left: -3px;
  cursor: nwse-resize;
}
.resize-bottom-right {
  right: -3px;
  bottom: -3px;
  cursor: nwse-resize;
}
.resize-top-right {
  top: -3px;
  right: -3px;
  cursor: nesw-resize;
}
.resize-bottom-left {
  bottom: -3px;
  left: -3px;
  cursor: nesw-resize;
}
</style>
