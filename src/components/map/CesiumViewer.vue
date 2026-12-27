<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { Viewer, Cartesian3, Color, Ion } from 'cesium'
import 'cesium/Build/Cesium/Widgets/widgets.css'

const container = ref<HTMLDivElement | null>(null)
let viewer: Viewer | null = null

onMounted(() => {
  if (!container.value) return
  Ion.defaultAccessToken = ''
  viewer = new Viewer(container.value, {
    animation: false,
    timeline: false,
    baseLayerPicker: false,
    geocoder: false,
    homeButton: false,
    sceneModePicker: false,
    navigationHelpButton: false,
    infoBox: false,
    selectionIndicator: false,
    fullscreenButton: false,
    baseLayer: false,
  })
  viewer.scene.backgroundColor = Color.fromCssColorString('#061a31')
  viewer.camera.flyTo({ destination: Cartesian3.fromDegrees(120.4, 37.4, 1800000), duration: 0.6 })
})

onBeforeUnmount(() => {
  viewer?.destroy()
  viewer = null
})
</script>

<template><div ref="container" class="cesium-viewer" /></template>

<style scoped lang="scss">
.cesium-viewer {
  position: absolute;
  inset: 0;
}
.cesium-viewer :deep(.cesium-viewer-bottom) {
  display: none;
}
.cesium-viewer :deep(.cesium-widget-credits) {
  display: none;
}
</style>
