<script setup lang="ts">
import { RouterLink } from 'vue-router'
import type { Project } from '@/types'

defineProps<{ project: Project }>()
</script>

<template>
  <RouterLink class="project-card panel" :to="`/project/${project.id}`">
    <div class="project-card-top">
      <span class="project-icon" :style="{ '--project-color': project.color }"><span>⌁</span></span>
      <span
        class="project-status"
        :class="project.status === '进行中' ? 'is-running' : project.status === '已完成' ? 'is-done' : 'is-draft'"
        >{{ project.status }}</span
      >
    </div>
    <h3>{{ project.name }}</h3>
    <p>{{ project.description }}</p>
    <div class="project-card-meta">
      <span>{{ project.type }}</span>
      <span>成员 {{ project.memberCount }} 人</span>
    </div>
    <div class="project-card-footer">
      <span>更新于 {{ project.updatedAt }}</span>
      <span class="enter-link">进入项目 →</span>
    </div>
  </RouterLink>
</template>

<style scoped lang="scss">
.project-card {
  display: block;
  padding: 20px;
  transition:
    transform 0.2s ease,
    border-color 0.2s ease,
    box-shadow 0.2s ease;
}
.project-card:hover {
  border-color: var(--q-border-strong);
  box-shadow: 0 18px 46px rgba(19, 83, 155, 0.28);
  transform: translateY(-3px);
}
.project-card-top,
.project-card-footer,
.project-card-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.project-icon {
  display: grid;
  width: 42px;
  height: 42px;
  place-items: center;
  border-radius: 12px;
  color: var(--q-text-on-primary);
  background: color-mix(in srgb, var(--project-color) 72%, var(--q-bg-surface-raised));
  font-size: 26px;
}
.project-icon span {
  transform: rotate(-35deg);
}
.project-status {
  padding: 3px 8px;
  border-radius: 4px;
  font-size: 11px;
}
.is-running {
  color: var(--q-success);
  background: var(--q-success-bg);
}
.is-done {
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.is-draft {
  color: var(--q-warning);
  background: var(--q-warning-bg);
}
h3 {
  margin: 22px 0 9px;
  color: var(--q-text-primary);
  font-size: 18px;
  font-weight: 600;
}
p {
  min-height: 44px;
  margin: 0;
  color: var(--q-text-secondary);
  line-height: 1.75;
}
.project-card-meta {
  justify-content: flex-start;
  margin: 20px 0;
  color: var(--q-text-secondary);
  font-size: 12px;
}
.project-card-meta span {
  padding: 3px 8px;
  border: 1px solid var(--q-border);
  border-radius: 4px;
  background: var(--q-bg-surface-soft);
}
.project-card-footer {
  padding-top: 14px;
  border-top: 1px solid var(--q-border);
  color: var(--q-text-muted);
  font-size: 11px;
}
.enter-link {
  color: var(--q-primary-hover);
}
</style>
