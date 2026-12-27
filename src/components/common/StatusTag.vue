<script setup lang="ts">
defineProps<{ value: string }>()
</script>

<template>
  <span
    class="status-tag"
    :class="{
      success: value === '已发布' || value === '已索引' || value === '已完成' || value === '成功' || value === '在线',
      warning: value === '审核中' || value === '处理中' || value === '构建中' || value === '运行中' || value === '进行中',
      error: value === '解析失败' || value === '失败' || value === '已超时',
      draft: value === '草稿' || value === '待配置',
      default: ![
        '已发布',
        '已索引',
        '已完成',
        '成功',
        '在线',
        '审核中',
        '处理中',
        '构建中',
        '运行中',
        '进行中',
        '解析失败',
        '失败',
        '已超时',
        '草稿',
        '待配置',
      ].includes(value),
    }"
    ><i />{{ value }}</span
  >
</template>

<style scoped lang="scss">
.status-tag {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 7px;
  border-radius: 4px;
  font-size: 11px;
}
.status-tag i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentColor;
}
.success {
  color: var(--q-success);
  background: var(--q-success-bg);
}
.warning {
  color: var(--q-warning);
  background: var(--q-warning-bg);
}
.error {
  color: var(--q-error);
  background: var(--q-error-bg);
}
.draft {
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.default {
  color: var(--q-text-secondary);
  background: var(--q-bg-surface-raised);
}
</style>
