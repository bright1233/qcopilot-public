<script setup lang="ts">
import { computed } from 'vue'
import { onBeforeUnmount, onMounted } from 'vue'
import { RouterView, useRouter } from 'vue-router'
import { theme as antdThemeConfig } from 'ant-design-vue'
import { useAuthStore } from '@/stores/auth'
import { useThemeStore } from '@/stores/theme'
import { AUTH_EXPIRED_EVENT } from '@/services/auth-events'

const router = useRouter()
const authStore = useAuthStore()
const themeStore = useThemeStore()
const antdTheme = computed(() => ({
  algorithm: themeStore.isDark ? antdThemeConfig.darkAlgorithm : antdThemeConfig.defaultAlgorithm,
  token: themeStore.isDark
    ? {
        colorPrimary: '#2f80ed',
        colorBgBase: '#061a31',
        colorBgContainer: '#0b2645',
        colorBgElevated: '#0b2a4a',
        colorText: '#e7f0fc',
        colorTextSecondary: '#98abc4',
        colorBorder: 'rgba(130, 173, 219, 0.18)',
      }
    : {
        colorPrimary: '#2f80ed',
        colorBgBase: '#edf3fa',
        colorBgContainer: '#ffffff',
        colorBgElevated: '#ffffff',
        colorText: '#173451',
        colorTextSecondary: '#55718f',
        colorBorder: 'rgba(66, 111, 153, 0.2)',
      },
}))
const handleAuthExpired = (): void => {
  authStore.clear()
  if (router.currentRoute.value.path !== '/login') {
    void router.replace({ path: '/login', query: { redirect: router.currentRoute.value.fullPath } })
  }
}

onMounted(() => window.addEventListener(AUTH_EXPIRED_EVENT, handleAuthExpired))
onBeforeUnmount(() => window.removeEventListener(AUTH_EXPIRED_EVENT, handleAuthExpired))
</script>

<template>
  <a-config-provider :theme="antdTheme">
    <RouterView />
  </a-config-provider>
</template>
