<script setup lang="ts">
import {
  AimOutlined,
  EditOutlined,
  FullscreenOutlined,
  HomeOutlined,
  MinusOutlined,
  PlusOutlined,
  ScanOutlined,
} from '@ant-design/icons-vue'

withDefaults(defineProps<{ activeTool?: 'measure' | 'draw' | null; is3d?: boolean }>(), { activeTool: null, is3d: false })
const emit = defineEmits<{ zoomIn: []; zoomOut: []; home: []; locate: []; fullscreen: []; measure: []; draw: []; toggle3d: [] }>()
</script>

<template>
  <div class="map-toolbar">
    <button type="button" title="定位" @click="emit('locate')"><AimOutlined /></button>
    <button type="button" title="测量" :class="{ active: activeTool === 'measure' }" @click="emit('measure')"><ScanOutlined /></button>
    <button type="button" title="绘制" :class="{ active: activeTool === 'draw' }" @click="emit('draw')"><EditOutlined /></button>
    <button type="button" title="放大" @click="emit('zoomIn')"><PlusOutlined /></button>
    <button type="button" title="缩小" @click="emit('zoomOut')"><MinusOutlined /></button>
    <button type="button" title="回到全图" @click="emit('home')"><HomeOutlined /></button>
    <button type="button" title="全屏" @click="emit('fullscreen')"><FullscreenOutlined /></button>
    <button type="button" title="3D 地球" :class="{ active: is3d }" @click="emit('toggle3d')">{{ is3d ? '2D' : '3D' }}</button>
  </div>
</template>

<style scoped lang="scss">
.map-toolbar {
  position: absolute;
  top: 24px;
  left: 12px;
  z-index: 4;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--q-border-strong);
  border-radius: 7px;
  background: var(--q-bg-surface);
  box-shadow: var(--q-shadow-md);
}
button {
  display: grid;
  width: 34px;
  height: 34px;
  place-items: center;
  border: 0;
  border-bottom: 1px solid var(--q-border);
  color: var(--q-text-secondary);
  background: transparent;
  cursor: pointer;
}
button:last-child {
  border-bottom: 0;
}
button:hover {
  color: var(--q-text-primary);
  background: var(--q-control-hover);
}
button.active {
  color: var(--q-text-primary);
  background: var(--q-info-bg);
}
</style>
