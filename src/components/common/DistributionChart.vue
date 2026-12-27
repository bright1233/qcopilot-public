<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ data: Array<{ name: string; value: number }>; total: number }>()

const normalizedData = computed(() => props.data.map((item) => ({ name: String(item.name), value: Math.max(0, Number(item.value) || 0) })))
const donutStyle = computed(() => {
  const total = normalizedData.value.reduce((sum, item) => sum + item.value, 0)
  if (!total) return { background: 'var(--q-bg-surface-raised)' }
  let offset = 0
  const stops = normalizedData.value.map((item, index) => {
    const start = offset
    offset += (item.value / total) * 360
    const color = ['var(--q-chart-blue)', 'var(--q-chart-teal)', 'var(--q-chart-purple)', 'var(--q-chart-yellow)'][index % 4]
    return `${color} ${start}deg ${offset}deg`
  })
  return { background: `conic-gradient(${stops.join(', ')})` }
})
</script>

<template>
  <div class="distribution-chart" aria-label="数据类型分布图">
    <div v-if="props.total > 0" class="donut" :style="donutStyle">
      <span>{{ props.total }}<small>总数</small></span>
    </div>
    <div v-else class="empty-chart">暂无分布数据</div>
  </div>
</template>

<style scoped>
.distribution-chart {
  display: grid;
  width: 100%;
  height: 150px;
  place-items: center;
}
.donut {
  display: grid;
  width: 116px;
  height: 116px;
  place-items: center;
  border: 15px solid var(--q-bg-surface);
  border-radius: 50%;
  color: var(--q-text-primary);
  font-size: 16px;
  font-weight: 600;
}
.donut span {
  display: grid;
  width: 76px;
  height: 76px;
  place-items: center;
  border-radius: 50%;
  background: var(--q-bg-surface);
}
.donut small {
  display: block;
  color: var(--q-text-muted);
  font-size: var(--q-meta-size);
  font-weight: 400;
}
.empty-chart {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
</style>
