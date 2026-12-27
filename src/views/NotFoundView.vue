<script setup lang="ts">
import { useRouter } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'

const router = useRouter()
</script>

<template>
  <AppLayout>
    <main class="not-found panel">
      <div class="eyebrow">QCopilot / 404</div>
      <h1>页面不存在</h1>
      <p>当前地址没有对应的功能页面，请返回项目工作台继续操作。</p>
      <a-button type="primary" @click="router.push('/projects')">返回项目工作台</a-button>
    </main>
  </AppLayout>
</template>

<style scoped>
.not-found {
  max-width: 720px;
  margin: 14vh auto;
  padding: 48px;
  text-align: center;
}
.eyebrow {
  color: #69b7ff;
  font-size: 12px;
  letter-spacing: 0.12em;
}
h1 {
  margin: 16px 0 8px;
  color: #eef6ff;
}
p {
  margin: 0 0 24px;
  color: #9ab5cf;
}
</style>
