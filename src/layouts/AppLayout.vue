<script setup lang="ts">
import AppHeader from '@/components/layout/AppHeader.vue'
import StatusBar from '@/components/layout/StatusBar.vue'
import { useThemeStore } from '@/stores/theme'

const themeStore = useThemeStore()
</script>

<template>
  <div class="page-shell" :class="{ 'light-theme': !themeStore.isDark }" :data-theme="themeStore.isDark ? 'dark' : 'light'">
    <AppHeader />
    <main class="app-main"><slot /></main>
    <StatusBar />
  </div>
</template>
