<script setup lang="ts">
import { RouterLink } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'
</script>

<template>
  <AppLayout>
    <div class="forbidden-page">
      <div class="forbidden-card panel">
        <div class="eyebrow">ACCESS CONTROL</div>
        <h1>暂无访问权限</h1>
        <p>当前账号没有访问该模块所需的能力 Token，请联系管理员授权。</p>
        <RouterLink to="/projects"><a-button type="primary">返回项目列表</a-button></RouterLink>
      </div>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.forbidden-page {
  display: grid;
  height: 100%;
  place-items: center;
}
.forbidden-card {
  width: min(520px, 90%);
  padding: 44px;
  text-align: center;
}
.forbidden-card h1 {
  margin: 14px 0 8px;
  color: #f2f7ff;
}
.forbidden-card p {
  margin: 0 0 24px;
  color: var(--q-text-secondary);
}
</style>
