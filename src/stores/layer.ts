import { defineStore } from 'pinia'
import { mockLayers } from '@/mock/layers'
import { getProjectLayers, updateProjectLayer } from '@/services/layer.service'
import { getApiErrorMessage, isApiMode } from '@/api/client'
import type { LayerFeatureStats, LayerItem, LayerLoadStatus } from '@/types'

export const useLayerStore = defineStore('layer', {
  state: () => ({
    layers: (isApiMode() ? [] : [...mockLayers]) as LayerItem[],
    loaded: false,
    loading: false,
    error: '',
    projectId: null as string | null,
    featureStats: {} as Record<string, LayerFeatureStats>,
    rasterStatus: {} as Record<string, LayerLoadStatus>,
  }),
  getters: {
    aiLayers: (state): LayerItem[] => state.layers.filter((layer) => layer.isAi),
  },
  actions: {
    async load(projectId?: string): Promise<void> {
      const previousProjectId = this.projectId
      this.projectId = projectId ?? null
      if (isApiMode() && !projectId) {
        this.layers = []
        this.featureStats = {}
        this.rasterStatus = {}
        this.loaded = true
        this.loading = false
        this.error = ''
        return
      }
      if (previousProjectId !== this.projectId) {
        this.layers = []
        this.featureStats = {}
        this.rasterStatus = {}
      }
      this.loading = true
      this.error = ''
      try {
        this.layers = await getProjectLayers(projectId ?? '')
      } catch (error: unknown) {
        this.error = getApiErrorMessage(error, '项目图层加载失败')
        if (!isApiMode()) this.layers = [...mockLayers]
      }
      this.loaded = true
      this.loading = false
    },
    async toggleLayer(id: string, visible: boolean): Promise<void> {
      const layer = this.layers.find((item) => item.id === id)
      if (!layer) return
      const previous = layer.visible
      layer.visible = visible
      if (isApiMode() && this.projectId) {
        try {
          Object.assign(layer, await updateProjectLayer(this.projectId, id, { visible }))
        } catch (error) {
          layer.visible = previous
          throw error
        }
      }
    },
    setFeatureStats(id: string, stats: LayerFeatureStats): void {
      this.featureStats[id] = stats
    },
    setRasterStatus(id: string, status: LayerLoadStatus): void {
      this.rasterStatus[id] = status
    },
    async setOpacity(id: string, opacity: number): Promise<void> {
      const layer = this.layers.find((item) => item.id === id)
      if (!layer) return
      const previous = layer.opacity ?? 1
      layer.opacity = opacity
      if (isApiMode() && this.projectId) {
        try {
          Object.assign(layer, await updateProjectLayer(this.projectId, id, { opacity }))
        } catch (error) {
          layer.opacity = previous
          throw error
        }
      }
    },
    addLayer(layer: LayerItem): void {
      const existing = this.layers.find((item) => item.id === layer.id)
      if (!existing) this.layers.push(layer)
      else {
        const defined = Object.fromEntries(Object.entries(layer).filter(([, value]) => value !== undefined))
        Object.assign(existing, defined)
      }
    },
    removeLayer(id: string): void {
      this.layers = this.layers.filter((layer) => layer.id !== id)
    },
  },
})
