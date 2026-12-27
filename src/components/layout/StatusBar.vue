<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useTaskStore } from '@/stores/task'
const taskStore = useTaskStore()
const activeTask = computed(() => taskStore.tasks.find((task) => task.status === 'running') ?? taskStore.tasks[0])
const online = ref(typeof navigator === 'undefined' ? true : navigator.onLine)
const updateOnline = (): void => {
  online.value = navigator.onLine
}
onMounted(() => {
  window.addEventListener('online', updateOnline)
  window.addEventListener('offline', updateOnline)
})
onBeforeUnmount(() => {
  window.removeEventListener('online', updateOnline)
  window.removeEventListener('offline', updateOnline)
})
</script>

<template>
  <footer class="status-bar">
    <div class="status-title">◌ <span>任务状态</span></div>
    <div class="status-chip running">
      <i />运行中 <b>{{ taskStore.runningCount }}</b>
    </div>
    <div class="status-chip waiting">
      <i />排队中 <b>{{ taskStore.waitingCount }}</b>
    </div>
    <div class="status-chip completed">
      <i />已完成 <b>{{ taskStore.completedCount }}</b>
    </div>
    <div class="status-chip failed">
      <i />失败 <b>{{ taskStore.failedCount }}</b>
    </div>
    <div v-if="activeTask" class="active-task">
      <span>{{ activeTask.message ?? '最近任务' }}</span>
      <div class="active-task-bar"><i :style="{ width: `${activeTask.progress}%` }" /></div>
      <b>{{ activeTask.progress }}%</b>
    </div>
    <div class="status-spacer" />
    <div class="save-status">
      会话状态 <span class="success-dot" :class="{ offline: !online }">{{ online ? '✓' : '!' }}</span> {{ online ? '已连接' : '离线' }}
    </div>
    <div class="network-status">
      网络状态 <span class="network-bars" :class="{ offline: !online }"><i /><i /><i /><i /></span>
    </div>
  </footer>
</template>

<style scoped lang="scss">
.status-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  height: var(--q-status-height);
  padding: 0 18px;
  border-top: 1px solid var(--q-statusbar-border);
  background: var(--q-statusbar-bg);
  color: var(--q-text-secondary);
  font-size: 12px;
}

.status-title {
  display: flex;
  gap: 6px;
  align-items: center;
  color: var(--q-status-title);
}
.status-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 6px;
  background: var(--q-status-chip-bg);
}
.status-chip i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}
.status-chip b {
  font-weight: 500;
  color: var(--q-text-primary);
}
.running {
  color: var(--q-primary-hover);
}
.waiting {
  color: var(--q-warning);
}
.completed {
  color: var(--q-success);
}
.failed {
  color: var(--q-error);
}
.status-spacer {
  flex: 1;
}
.save-status {
  display: flex;
  align-items: center;
  gap: 6px;
}
.success-dot {
  display: inline-grid;
  width: 15px;
  height: 15px;
  place-items: center;
  border-radius: 50%;
  color: var(--q-text-inverse);
  background: var(--q-success);
  font-size: 10px;
  font-weight: 700;
}
.success-dot.offline {
  color: var(--q-text-on-primary);
  background: var(--q-error);
}
.network-status {
  display: flex;
  align-items: center;
  gap: 7px;
  padding-left: 18px;
  border-left: 1px solid var(--q-border);
}
.network-bars {
  display: flex;
  align-items: end;
  gap: 2px;
  height: 15px;
}
.network-bars i {
  width: 3px;
  border-radius: 2px;
  background: var(--q-success);
}
.network-bars i:nth-child(1) {
  height: 5px;
}
.network-bars i:nth-child(2) {
  height: 8px;
}
.network-bars i:nth-child(3) {
  height: 11px;
}
.network-bars i:nth-child(4) {
  height: 14px;
}
.network-bars.offline i {
  background: var(--q-error);
}
.active-task {
  display: flex;
  min-width: 170px;
  max-width: 280px;
  align-items: center;
  gap: 7px;
  margin-left: 4px;
  color: var(--q-text-secondary);
  font-size: 10px;
}
.active-task > span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.active-task-bar {
  width: 58px;
  height: 5px;
  overflow: hidden;
  border-radius: 5px;
  background: var(--q-status-active-bg);
}
.active-task-bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--q-status-active-gradient);
  transition: width 0.3s ease;
}
.active-task b {
  color: var(--q-text-primary);
  font-weight: 500;
}
@media (max-width: 1160px) {
  .active-task {
    display: none;
  }
}
</style>
