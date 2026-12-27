import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import cesium from 'vite-plugin-cesium'

export default defineConfig({
  plugins: [vue(), cesium()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '0.0.0.0',
    port: 6001,
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          const normalizedId = id.replaceAll('\\', '/')
          if (!normalizedId.includes('/node_modules/')) return undefined
          if (normalizedId.includes('/node_modules/cesium/')) return 'vendor-cesium'
          if (normalizedId.includes('/node_modules/echarts/')) return 'vendor-echarts'
          if (normalizedId.includes('/node_modules/@vue-flow/')) return 'vendor-vue-flow'
          if (normalizedId.includes('/node_modules/@tiptap/')) return 'vendor-tiptap'
          if (normalizedId.includes('/node_modules/ol/')) return 'vendor-openlayers'
          if (normalizedId.includes('/node_modules/ant-design-vue/') || normalizedId.includes('/node_modules/@ant-design/'))
            return 'vendor-antd'
          return undefined
        },
      },
    },
  },
})
