import { computed, ref, watch } from 'vue'
import { defineStore } from 'pinia'

type ThemeMode = 'dark' | 'light'

const THEME_STORAGE_KEY = 'qcopilot.theme'

const getInitialMode = (): ThemeMode => {
  if (typeof window === 'undefined') return 'dark'

  const storedMode = window.localStorage.getItem(THEME_STORAGE_KEY)
  if (storedMode === 'dark' || storedMode === 'light') return storedMode

  return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
}

const applyTheme = (isDark: boolean): void => {
  if (typeof document === 'undefined') return

  const root = document.documentElement
  root.dataset.theme = isDark ? 'dark' : 'light'
  root.classList.toggle('light-theme', !isDark)
  root.style.colorScheme = isDark ? 'dark' : 'light'
}

export const useThemeStore = defineStore('theme', () => {
  const isDark = ref(getInitialMode() === 'dark')
  const themeMode = computed<ThemeMode>(() => (isDark.value ? 'dark' : 'light'))
  const themeLabel = computed(() => (isDark.value ? '切换浅色模式' : '切换深色模式'))

  applyTheme(isDark.value)

  const toggle = (): void => {
    isDark.value = !isDark.value
  }

  watch(isDark, (value) => {
    applyTheme(value)
    if (typeof window !== 'undefined') window.localStorage.setItem(THEME_STORAGE_KEY, value ? 'dark' : 'light')
  })

  if (typeof window !== 'undefined') {
    window.addEventListener('storage', (event) => {
      if (event.key === THEME_STORAGE_KEY && (event.newValue === 'dark' || event.newValue === 'light')) {
        isDark.value = event.newValue === 'dark'
      }
    })
  }

  return { isDark, themeMode, themeLabel, toggle }
})
