<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
import { ToolOutlined, ArrowLeftOutlined } from '@ant-design/icons-vue'

const route = useRoute()
const title = computed(() => String(route.meta.title ?? '管理模块'))
const description = computed(() => String(route.meta.description ?? '该模块将在后续阶段接入。'))
</script>

<template>
  <AppLayout>
    <div class="placeholder-page">
      <div class="placeholder-card panel">
        <span class="placeholder-icon"><ToolOutlined /></span>
        <div class="eyebrow">NEXT PHASE</div>
        <h1>{{ title }}</h1>
        <p>{{ description }}</p>
        <RouterLink to="/projects"
          ><a-button type="primary"><ArrowLeftOutlined />返回项目列表</a-button></RouterLink
        >
      </div>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.placeholder-page {
  display: grid;
  height: 100%;
  place-items: center;
  background: radial-gradient(circle at 50% 30%, rgba(34, 101, 171, 0.15), transparent 35%);
}
.placeholder-card {
  width: min(560px, 90%);
  padding: 48px;
  text-align: center;
}
.placeholder-icon {
  display: grid;
  width: 60px;
  height: 60px;
  margin: 0 auto 20px;
  place-items: center;
  border-radius: 16px;
  color: #64bbff;
  background: rgba(47, 128, 237, 0.16);
  font-size: 30px;
}
.placeholder-card h1 {
  margin: 13px 0 8px;
  color: #f0f6ff;
}
.placeholder-card p {
  margin: 0 0 26px;
  color: var(--q-text-secondary);
}
</style>
