<script setup lang="ts">
defineProps<{ eyebrow: string; title: string; description: string }>()
</script>

<template>
  <div class="page-header">
    <div>
      <div class="eyebrow">{{ eyebrow }}</div>
      <h1>{{ title }}</h1>
      <p>{{ description }}</p>
    </div>
    <div class="page-header-actions"><slot /></div>
  </div>
</template>

<style scoped lang="scss">
.page-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: var(--q-space-5);
  width: 100%;
  margin-bottom: var(--q-space-6);
}
.page-header h1 {
  margin: 6px 0 5px;
  color: var(--q-text-primary);
  font-size: 26px;
  font-weight: 600;
  line-height: 1.25;
}
.page-header p {
  margin: 0;
  color: var(--q-text-secondary);
  font-size: 13px;
  line-height: 1.55;
}
.page-header-actions {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: var(--q-space-2);
}

@media (max-width: 760px) {
  .page-header {
    align-items: flex-start;
    flex-direction: column;
    margin-bottom: var(--q-space-5);
  }

  .page-header-actions {
    width: 100%;
  }

  .page-header-actions :deep(.ant-btn) {
    flex: 1 1 auto;
  }
}
</style>
