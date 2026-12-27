<script setup lang="ts">
defineProps<{ label: string; value: string | number; hint: string; icon: string; color: string }>()
</script>

<template>
  <div class="metric-card panel">
    <span class="metric-icon" :style="{ color, background: `color-mix(in srgb, ${color} 16%, transparent)` }">{{ icon }}</span>
    <div>
      <span class="metric-label">{{ label }}</span
      ><strong>{{ value }}</strong
      ><small>{{ hint }}</small>
    </div>
  </div>
</template>

<style scoped lang="scss">
.metric-card {
  display: flex;
  align-items: center;
  gap: 14px;
  min-height: 105px;
  padding: 16px;
  box-shadow: none;
}
.metric-icon {
  display: grid;
  width: 42px;
  height: 42px;
  flex: 0 0 42px;
  place-items: center;
  border-radius: 11px;
  font-size: 22px;
}
.metric-card div {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 5px;
}
.metric-label {
  color: var(--q-text-secondary);
  font-size: 12px;
}
.metric-card strong {
  color: var(--q-text-primary);
  font-size: 25px;
  font-weight: 600;
  line-height: 1;
}
.metric-card small {
  color: var(--q-success);
  font-size: var(--q-meta-size);
}
</style>
