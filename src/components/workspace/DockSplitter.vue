<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import type { WorkspaceDockZone } from '@/stores/workspaceLayout'

const props = defineProps<{
  zone: Exclude<WorkspaceDockZone, 'float'>
  size: number
  min: number
  max: number
}>()
const emit = defineEmits<{ update: [size: number] }>()
const dragging = ref<{ start: number; size: number } | null>(null)

const onMove = (event: PointerEvent): void => {
  if (!dragging.value) return
  const delta =
    props.zone === 'left'
      ? event.clientX - dragging.value.start
      : props.zone === 'right'
        ? dragging.value.start - event.clientX
        : props.zone === 'top'
          ? event.clientY - dragging.value.start
          : dragging.value.start - event.clientY
  emit('update', Math.max(props.min, Math.min(props.max, dragging.value.size + delta)))
}
const finish = (): void => {
  dragging.value = null
  window.removeEventListener('pointermove', onMove)
  window.removeEventListener('pointerup', finish)
}
const start = (event: PointerEvent): void => {
  event.preventDefault()
  dragging.value = { start: props.zone === 'left' || props.zone === 'right' ? event.clientX : event.clientY, size: props.size }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', finish)
}
onBeforeUnmount(finish)
</script>

<template>
  <span
    class="dock-splitter"
    :class="[`dock-splitter-${zone}`]"
    role="separator"
    :aria-orientation="zone === 'left' || zone === 'right' ? 'vertical' : 'horizontal'"
    @pointerdown="start"
  />
</template>

<style scoped lang="scss">
.dock-splitter {
  z-index: 15;
  display: block;
  flex: 0 0 8px;
  background: transparent;
  transition: background 0.15s ease;
}
.dock-splitter:hover,
.dock-splitter:active {
  background: var(--q-control-hover);
}
.dock-splitter-left,
.dock-splitter-right {
  width: 8px;
  cursor: ew-resize;
}
.dock-splitter-top,
.dock-splitter-bottom {
  height: 8px;
  cursor: ns-resize;
}
</style>
