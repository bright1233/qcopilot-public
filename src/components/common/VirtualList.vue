<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const props = withDefaults(
  defineProps<{
    itemCount: number
    itemHeight: number
    overscan?: number
    maxHeight?: string
  }>(),
  {
    overscan: 6,
    maxHeight: '100%',
  },
)

const viewport = ref<HTMLElement | null>(null)
const scrollTop = ref(0)
const viewportHeight = ref(480)
let resizeObserver: ResizeObserver | null = null

const startIndex = computed(() => Math.max(0, Math.floor(scrollTop.value / props.itemHeight) - props.overscan))
const endIndex = computed(() =>
  Math.min(props.itemCount, Math.ceil((scrollTop.value + viewportHeight.value) / props.itemHeight) + props.overscan),
)
const visibleIndexes = computed(() =>
  Array.from({ length: Math.max(0, endIndex.value - startIndex.value) }, (_, offset) => startIndex.value + offset),
)
const contentHeight = computed(() => Math.max(0, props.itemCount * props.itemHeight))

const onScroll = (event: Event): void => {
  scrollTop.value = (event.target as HTMLElement).scrollTop
}

onMounted(() => {
  if (!viewport.value) return
  viewportHeight.value = viewport.value.clientHeight || viewportHeight.value
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(([entry]) => {
      viewportHeight.value = entry?.contentRect.height || viewportHeight.value
    })
    resizeObserver.observe(viewport.value)
  }
})

onBeforeUnmount(() => resizeObserver?.disconnect())
</script>

<template>
  <div ref="viewport" class="virtual-list" :style="{ maxHeight: props.maxHeight }" role="list" @scroll="onScroll">
    <div class="virtual-list-content" :style="{ height: `${contentHeight}px` }">
      <div
        v-for="index in visibleIndexes"
        :key="index"
        class="virtual-list-item"
        :style="{ height: `${props.itemHeight}px`, transform: `translateY(${index * props.itemHeight}px)` }"
        role="listitem"
      >
        <slot :index="index" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.virtual-list {
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}

.virtual-list-content {
  position: relative;
  width: 100%;
}

.virtual-list-item {
  position: absolute;
  top: 0;
  right: 0;
  left: 0;
  box-sizing: border-box;
}
</style>
