<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import OlMap from 'ol/Map'
import View from 'ol/View'
import TileLayer from 'ol/layer/Tile'
import type BaseLayer from 'ol/layer/Base'
import VectorLayer from 'ol/layer/Vector'
import VectorTileLayer from 'ol/layer/VectorTile'
import WebGLTileLayer, { type Style as WebGLTileStyle } from 'ol/layer/WebGLTile'
import VectorSource from 'ol/source/Vector'
import XYZ from 'ol/source/XYZ'
import TileWMS from 'ol/source/TileWMS'
import WMTS, { optionsFromCapabilities } from 'ol/source/WMTS'
import WMTSCapabilities from 'ol/format/WMTSCapabilities'
import VectorTileSource from 'ol/source/VectorTile'
import MVT from 'ol/format/MVT'
import GeoTIFF from 'ol/source/GeoTIFF'
import GeoJSON from 'ol/format/GeoJSON'
import { fromLonLat, toLonLat, transformExtent } from 'ol/proj'
import ScaleLine from 'ol/control/ScaleLine'
import { Circle as CircleStyle, Fill, Stroke, Style, Text as TextStyle } from 'ol/style'
import Draw, { type DrawEvent } from 'ol/interaction/Draw'
import { getArea, getLength } from 'ol/sphere'
import type Feature from 'ol/Feature'
import type Geometry from 'ol/geom/Geometry'
import type { MapBrowserEvent } from 'ol'
import type { LayerItem } from '@/types'
import { useLayerStore } from '@/stores/layer'
import { boundaryGeoJson, depositsGeoJson, faultsGeoJson, predictionGeoJson } from '@/mock/geo'
import MapToolbar from '@/components/map/MapToolbar.vue'
import { absoluteApiUrl, apiGet, apiRequestHeaders, isApiMode } from '@/api/client'
import { useProjectStore } from '@/stores/project'
import {
  hazardLevelColor,
  layerColor,
  rasterStyleLabel,
  resolveHazardLevel,
  resolveLayerStyleKey,
  type LayerStyleKey,
} from '@/utils/layerStyle'

const mapElement = ref<HTMLDivElement | null>(null)
const mapFrame = ref<HTMLDivElement | null>(null)
const popup = ref<{ name: string; x: number; y: number; details: Array<{ label: string; value: string }> } | null>(null)
const layerStore = useLayerStore()
const projectStore = useProjectStore()
const projectName = computed(() => projectStore.currentProject?.name ?? '当前项目')
const projectId = computed(() => projectStore.currentProject?.id ?? layerStore.projectId ?? '')
const is3d = ref(false)
// Keep Cesium out of the 2D workspace's initial module graph.  The renderer
// and its 14 MB runtime are fetched only after the user switches to 3D.
const CesiumViewer = defineAsyncComponent(() => import('@/components/map/CesiumViewer.vue'))
const toolMessage = ref('')
const cursorCoordinate = ref('—')
const zoomLevel = ref('—')
const activeTool = ref<'measure' | 'draw' | null>(null)
const legendOpen = ref(false)
type LegendItem = { id: string; label: string; color: string; detail?: string; symbol?: 'line' | 'point' }
const featureValueStats = ref<Record<string, Record<string, number>>>({})
let map: OlMap | null = null
const olLayers = new Map<string, BaseLayer>()
let layerLoadController: AbortController | null = null
let layerLoadVersion = 0
let resizeObserver: ResizeObserver | null = null
const drawingSource = new VectorSource()
let drawingLayer: VectorLayer<VectorSource> | null = null
let drawInteraction: Draw | null = null
const visibleLegendLayers = computed<LegendItem[]>(() =>
  layerStore.layers
    .filter((layer) => layer.visible)
    .flatMap((layer) => {
      const styleKey = resolveLayerStyleKey(layer)
      if (styleKey === 'hazards') {
        const counts = featureValueStats.value[layer.id] ?? {}
        return [
          {
            id: `${layer.id}:small`,
            label: `${layer.name} · 小型`,
            color: '#22C55E',
            detail: counts['小型']?.toLocaleString(),
            symbol: 'point',
          },
          {
            id: `${layer.id}:medium`,
            label: `${layer.name} · 中型`,
            color: '#F59E0B',
            detail: counts['中型']?.toLocaleString(),
            symbol: 'point',
          },
          {
            id: `${layer.id}:large`,
            label: `${layer.name} · 大型`,
            color: '#EF4444',
            detail: counts['大型']?.toLocaleString(),
            symbol: 'point',
          },
          {
            id: `${layer.id}:unknown`,
            label: `${layer.name} · 未知`,
            color: '#94A3B8',
            detail: counts['未知']?.toLocaleString(),
            symbol: 'point',
          },
        ]
      }
      if (styleKey === 'gold_deposits') {
        const stats = layerStore.featureStats[layer.id]
        return [
          {
            id: `${layer.id}:gold`,
            label: `${layer.name} · 金矿点`,
            color: '#F59E0B',
            detail: stats ? `${stats.loaded.toLocaleString()}/${stats.total.toLocaleString()}` : layer.featureTotal?.toLocaleString(),
            symbol: 'point',
          },
        ]
      }
      const stats = layerStore.featureStats[layer.id]
      if (layer.type === 'raster') {
        const rasterStats = layer.rasterStatistics ?? layer.legendConfig ?? {}
        const min = typeof rasterStats.min === 'number' ? rasterStats.min.toFixed(1) : '—'
        const max = typeof rasterStats.max === 'number' ? rasterStats.max.toFixed(1) : '—'
        const unit =
          typeof rasterStats.unit === 'string' ? rasterStats.unit : layer.colorRamp === 'aspect' || layer.colorRamp === 'slope' ? '°' : 'm'
        return [
          {
            id: layer.id,
            label: `${layer.name} · ${rasterStyleLabel(layer)}`,
            color: layerColor(layer),
            detail: `${min}–${max} ${unit}`,
            symbol: 'line',
          },
        ]
      }
      const detail = stats
        ? `${stats.loaded.toLocaleString()}/${stats.total.toLocaleString()}`
        : layer.featureTotal !== undefined
          ? `0/${layer.featureTotal.toLocaleString()}`
          : undefined
      return [{ id: layer.id, label: layer.name, color: layerColor(layer), detail, symbol: styleKey === 'earthquakes' ? 'point' : 'line' }]
    }),
)
const visibleDemLoaded = computed(() =>
  layerStore.layers.some(
    (layer) =>
      layer.visible &&
      layer.type === 'raster' &&
      (layer.colorRamp === 'elevation' || layer.name.includes('DEM') || layer.name.includes('高程')) &&
      layerStore.rasterStatus[layer.id] === 'loaded',
  ),
)
const sourceCrsLabel = computed(() => {
  const values = Array.from(
    new Set(layerStore.layers.filter((layer) => layer.visible && layer.sourceCrs).map((layer) => layer.sourceCrs as string)),
  )
  return values.length ? values.join(' / ') : '—'
})
const elevationServiceLabel = computed(() => {
  const visibleLayers = layerStore.layers.filter((layer) => layer.visible)
  if (visibleLayers.some((layer) => layer.elevationStatus === 'available')) return '已配置'
  if (visibleLayers.some((layer) => layer.elevationStatus === 'unavailable')) return '服务不可用'
  return '依赖未配置'
})

const createVectorLayer = (key: LayerStyleKey, id: string): VectorLayer<VectorSource> => {
  const collection =
    key === 'boundary' ? boundaryGeoJson : key === 'faults' ? faultsGeoJson : key === 'hazards' ? depositsGeoJson : predictionGeoJson
  const source = new VectorSource({
    features: isApiMode() ? [] : (new GeoJSON().readFeatures(collection, { featureProjection: 'EPSG:3857' }) as Feature<Geometry>[]),
  })
  const vectorLayer = new VectorLayer({ source })
  if (key === 'hazards') {
    vectorLayer.setStyle((feature) => {
      const rawLevel = feature.get('danger_level') ?? feature.get('risk_level')
      const level = resolveHazardLevel(rawLevel)
      const radius = level === 'large' ? 9 : level === 'medium' ? 7 : level === 'small' ? 5 : 6
      const color = hazardLevelColor(rawLevel)
      return new Style({
        image: new CircleStyle({
          radius,
          fill: new Fill({ color: level === 'unknown' ? 'rgba(148, 163, 184, 0.18)' : color }),
          stroke: new Stroke({ color: level === 'unknown' ? color : '#fff7ed', width: 1.5 }),
        }),
      })
    })
  } else if (key === 'earthquakes') {
    vectorLayer.setStyle((feature) => {
      const magnitude = Number(feature.get('magnitude') ?? 0)
      return new Style({
        image: new CircleStyle({
          radius: Math.max(4, Math.min(11, 4 + magnitude * 1.2)),
          fill: new Fill({ color: '#a855f7' }),
          stroke: new Stroke({ color: '#f3e8ff', width: 1.5 }),
        }),
      })
    })
  } else if (key === 'gold_deposits') {
    vectorLayer.setStyle(
      new Style({
        image: new CircleStyle({
          radius: 7,
          fill: new Fill({ color: '#F59E0B' }),
          stroke: new Stroke({ color: '#FFF7ED', width: 1.8 }),
        }),
      }),
    )
  } else if (key === 'roads') {
    vectorLayer.setStyle((feature) => {
      const highway = String(feature.get('highway') ?? '').toLowerCase()
      const color =
        highway.includes('motorway') || highway.includes('trunk') ? '#f97316' : highway.includes('primary') ? '#facc15' : '#cbd5e1'
      const width = highway.includes('motorway') || highway.includes('trunk') ? 2.4 : highway.includes('primary') ? 1.8 : 1.1
      return new Style({ stroke: new Stroke({ color, width }) })
    })
  } else if (key === 'waterways') {
    vectorLayer.setStyle(new Style({ stroke: new Stroke({ color: '#22d3ee', width: 1.7 }) }))
  } else if (key === 'boundary') {
    vectorLayer.setStyle(
      new Style({
        fill: new Fill({ color: 'rgba(248, 250, 252, 0.04)' }),
        stroke: new Stroke({ color: '#f8fafc', width: 2, lineDash: [7, 5] }),
      }),
    )
  } else if (key === 'faults') {
    vectorLayer.setStyle(new Style({ stroke: new Stroke({ color: '#ef626e', width: 2, lineDash: [10, 7] }) }))
  } else {
    vectorLayer.setStyle((feature) => {
      const probability = Number(feature.get('probability') ?? 0.6)
      const alpha = Math.max(0.16, Math.min(0.48, probability * 0.5))
      return new Style({ fill: new Fill({ color: `rgba(181, 75, 245, ${alpha})` }), stroke: new Stroke({ color: '#cb8cff', width: 1.5 }) })
    })
  }
  vectorLayer.set('layerId', id)
  return vectorLayer
}

const createRasterStyle = (layer: LayerItem): WebGLTileStyle => {
  const text = `${layer.id} ${layer.name} ${layer.category ?? ''}`.toLowerCase()
  const stats = layer.rasterStatistics ?? {}
  const dataMin = typeof stats.min === 'number' && Number.isFinite(stats.min) ? stats.min : 0
  const dataMax = typeof stats.max === 'number' && Number.isFinite(stats.max) ? stats.max : 1
  const max = Math.max(dataMax, dataMin + 1)
  const mid = dataMin + (max - dataMin) * 0.35
  const high = dataMin + (max - dataMin) * 0.7
  const noData = typeof stats.nodata === 'number' && Number.isFinite(stats.nodata) ? stats.nodata : null
  const withNoDataTransparency = (color: unknown): WebGLTileStyle =>
    ({
      color: noData === null ? color : ['case', ['==', ['band', 1], noData], 'rgba(0, 0, 0, 0)', color],
    }) as WebGLTileStyle
  if (text.includes('slope') || text.includes('坡度')) {
    return withNoDataTransparency([
      'interpolate',
      ['linear'],
      ['band', 1],
      dataMin,
      '#166534',
      5,
      '#84cc16',
      15,
      '#facc15',
      30,
      '#f97316',
      45,
      '#dc2626',
      90,
      '#7f1d1d',
    ])
  }
  if (text.includes('aspect') || text.includes('坡向')) {
    return withNoDataTransparency([
      'interpolate',
      ['linear'],
      ['band', 1],
      0,
      '#2563eb',
      90,
      '#22c55e',
      180,
      '#facc15',
      270,
      '#f97316',
      360,
      '#2563eb',
    ])
  }
  if (text.includes('relief') || text.includes('起伏')) {
    return withNoDataTransparency([
      'interpolate',
      ['linear'],
      ['band', 1],
      dataMin,
      '#ecfccb',
      mid,
      '#84cc16',
      high,
      '#b45309',
      max,
      '#78350f',
    ])
  }
  return withNoDataTransparency([
    'interpolate',
    ['linear'],
    ['band', 1],
    dataMin,
    '#14532d',
    mid,
    '#22c55e',
    high,
    '#facc15',
    max,
    '#7c2d12',
  ])
}

const createRasterLayer = (layer: LayerItem): WebGLTileLayer | null => {
  if (!layer.rasterEndpoint) return null
  const source = new GeoTIFF({
    sources: [
      {
        url: absoluteApiUrl(layer.rasterEndpoint),
        loader: async (url, headers, signal) => {
          // GeoTIFF.js uses Range requests to read only the needed blocks.
          // Preserve those headers while adding QCopilot project/request
          // headers; dropping Range makes a valid 206 endpoint look broken.
          const response = await fetch(url, {
            headers: { ...apiRequestHeaders(), ...(headers ?? {}) },
            signal,
          })
          if (!response.ok) throw new Error(`栅格服务返回 HTTP ${response.status}`)
          return response
        },
      },
    ],
    normalize: false,
    transition: 0,
  })
  const rasterLayer = new WebGLTileLayer({ source, opacity: layer.opacity ?? 1, style: createRasterStyle(layer) })
  layerStore.setRasterStatus(layer.id, 'loading')
  const syncRasterStatus = (): void => {
    const state = source.getState()
    if (state === 'ready') layerStore.setRasterStatus(layer.id, 'loaded')
    if (state === 'error') layerStore.setRasterStatus(layer.id, 'error')
  }
  source.on('change', syncRasterStatus)
  syncRasterStatus()
  rasterLayer.set('layerId', layer.id)
  return rasterLayer
}

const registeredBaseMaps: Record<string, { url: string; attributions: string }> = {
  'base-terrain': {
    url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    attributions: '© OpenStreetMap contributors',
  },
  'base-satellite': {
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    attributions: 'Tiles © Esri',
  },
}

const createRegisteredBaseMap = (layer: LayerItem): TileLayer<XYZ> | null => {
  const config = registeredBaseMaps[layer.id]
  if (!config) return null
  const baseLayer = new TileLayer({
    source: new XYZ({ url: config.url, attributions: config.attributions, crossOrigin: 'anonymous' }),
    opacity: layer.opacity ?? 1,
  })
  baseLayer.set('layerId', layer.id)
  return baseLayer
}

const createServiceLayer = async (
  layer: LayerItem,
  signal?: AbortSignal,
): Promise<TileLayer<TileWMS | WMTS | XYZ> | VectorTileLayer | null> => {
  if (!layer.serviceType || !layer.serviceUrl) return null
  const url = layer.serviceUrl
  const params = Object.fromEntries(Object.entries(layer.serviceParams ?? {}).map(([key, value]) => [key, String(value)]))
  if (layer.serviceType === 'wms') {
    const source = new TileWMS({
      url,
      params: {
        LAYERS: layer.serviceLayers ?? '',
        TILED: true,
        ...params,
      },
      crossOrigin: 'anonymous',
      serverType: 'geoserver',
    })
    const serviceLayer = new TileLayer({ source, opacity: layer.opacity ?? 1 })
    serviceLayer.set('layerId', layer.id)
    return serviceLayer
  }
  // XYZ templates are also accepted for WMTS registrations.  This keeps the
  // browser renderer deterministic while allowing a WMTS gateway to expose a
  // standard {z}/{x}/{y} tile template.  A capabilities-only WMTS binding is
  // resolved below through GetCapabilities so its matrix set is not guessed.
  if ((layer.serviceType === 'xyz' || layer.serviceType === 'wmts') && /\{[zxy]\}/u.test(url)) {
    const source = new XYZ({ url, crossOrigin: 'anonymous', attributions: layer.serviceParams?.attribution as string | undefined })
    const serviceLayer = new TileLayer({ source, opacity: layer.opacity ?? 1 })
    serviceLayer.set('layerId', layer.id)
    return serviceLayer
  }
  if (layer.serviceType === 'vector_tile' && /\{[zxy]\}/u.test(url)) {
    const source = new VectorTileSource({ url, format: new MVT() })
    const serviceLayer = new VectorTileLayer({
      source,
      opacity: layer.opacity ?? 1,
      style: new Style({
        fill: new Fill({ color: 'rgba(59, 130, 246, 0.18)' }),
        stroke: new Stroke({ color: '#2563eb', width: 1.2 }),
      }),
    })
    serviceLayer.set('layerId', layer.id)
    return serviceLayer
  }
  if (layer.serviceType === 'wmts') {
    const capabilitiesUrl = `${url}${url.includes('?') ? '&' : '?'}SERVICE=WMTS&REQUEST=GetCapabilities`
    const response = await fetch(capabilitiesUrl, { signal })
    if (!response.ok) return null
    const capabilities = new WMTSCapabilities().read(await response.text())
    const options = optionsFromCapabilities(capabilities, {
      layer: layer.serviceLayers,
      matrixSet: layer.serviceMatrixSet,
      projection: layer.sourceCrs ?? 'EPSG:3857',
    })
    if (!options) return null
    const source = new WMTS({ ...options, crossOrigin: 'anonymous' })
    const serviceLayer = new TileLayer({ source, opacity: layer.opacity ?? 1 })
    serviceLayer.set('layerId', layer.id)
    return serviceLayer
  }
  return null
}

const syncLayerVisibility = (): void => {
  layerStore.layers.forEach((layer) => {
    const olLayer = olLayers.get(layer.id)
    if (olLayer) {
      olLayer.setVisible(layer.visible)
      olLayer.setOpacity(layer.opacity ?? 1)
    }
  })
}

const zoomToLayerExtent = (layer: VectorLayer<VectorSource>): void => {
  if (!map) return
  const extent = layer.getSource()?.getExtent()
  if (!extent || extent.some((value) => !Number.isFinite(value))) return
  map.getView().fit(extent, { padding: [42, 42, 42, 42], duration: 500, maxZoom: 10 })
}

const loadResultFeatures = async (layer: LayerItem, signal?: AbortSignal): Promise<{ features: Feature<Geometry>[]; total: number }> => {
  if (!layer.featureEndpoint || !projectId.value) return { features: [], total: 0 }
  const path = layer.featureEndpoint.replace(/^\/api\/v1/u, '')
  const items: Array<Record<string, unknown>> = []
  let offset = 0
  let total = 0
  // Use the project extent for the initial load.  The map starts at a global
  // fallback view, so querying that viewport would return zero features for a
  // project such as Assam before `zoomToDefault()` has run.
  const projectBbox = projectStore.currentProject?.bbox
  const mapSize = map?.getSize()
  const mapExtent = map && mapSize ? map.getView().calculateExtent(mapSize) : undefined
  const bbox = projectBbox ?? (mapExtent ? transformExtent(mapExtent, 'EPSG:3857', 'EPSG:4326') : undefined)
  do {
    const response = await apiGet<{ items: Array<Record<string, unknown>>; total?: number }>(path, {
      signal,
      params: {
        project_id: projectId.value,
        offset,
        limit: 500,
        bbox: bbox?.join(','),
      },
    })
    total = Number(response.total ?? total)
    items.push(...response.items)
    offset += response.items.length
    if (!response.items.length || offset >= total) break
  } while (offset < total)
  const features = items.flatMap((item) => {
    let geometry: unknown = item.geom
    if (typeof geometry === 'string') {
      try {
        geometry = JSON.parse(geometry) as unknown
      } catch {
        return []
      }
    }
    if (!geometry || typeof geometry !== 'object' || !('type' in geometry) || !('coordinates' in geometry)) return []
    const properties = Object.fromEntries(Object.entries(item).filter(([key]) => key !== 'geom'))
    return [{ type: 'Feature' as const, properties, geometry }]
  })
  return {
    features: new GeoJSON().readFeatures(
      { type: 'FeatureCollection', features },
      { featureProjection: 'EPSG:3857' },
    ) as Feature<Geometry>[],
    total,
  }
}

const recordFeatureValueStats = (layer: LayerItem, features: Feature<Geometry>[]): void => {
  if (resolveLayerStyleKey(layer) !== 'hazards') return
  const counts: Record<string, number> = {}
  features.forEach((feature) => {
    const level = resolveHazardLevel(feature.get('danger_level') ?? feature.get('risk_level'))
    const label = level === 'small' ? '小型' : level === 'medium' ? '中型' : level === 'large' ? '大型' : '未知'
    counts[label] = (counts[label] ?? 0) + 1
  })
  featureValueStats.value[layer.id] = counts
}

const styleResultLayer = (vectorLayer: VectorLayer<VectorSource>): void => {
  vectorLayer.setStyle((feature) => {
    const geometryType = feature.getGeometry()?.getType()
    if (geometryType === 'Point' || geometryType === 'MultiPoint') {
      return new Style({
        image: new CircleStyle({ radius: 6, fill: new Fill({ color: '#c58cff' }), stroke: new Stroke({ color: '#f4e8ff', width: 1.5 }) }),
      })
    }
    return new Style({ fill: new Fill({ color: 'rgba(181, 75, 245, 0.28)' }), stroke: new Stroke({ color: '#d49cff', width: 2 }) })
  })
}

const addAiLayers = async (): Promise<void> => {
  if (!map) return
  for (const layer of layerStore.aiLayers.filter((item) => item.visible)) {
    if (olLayers.has(layer.id)) continue
    const vectorLayer = createVectorLayer('result', layer.id)
    if (layer.featureEndpoint) {
      try {
        const result = await loadResultFeatures(layer)
        vectorLayer.getSource()?.clear()
        vectorLayer.getSource()?.addFeatures(result.features)
        layerStore.setFeatureStats(layer.id, { loaded: result.features.length, total: result.total, status: 'loaded' })
        styleResultLayer(vectorLayer)
      } catch {
        layerStore.setFeatureStats(layer.id, { loaded: 0, total: 0, status: 'error' })
        // Keep the layer visible and let the query card expose the API error context.
      }
    }
    map.addLayer(vectorLayer)
    olLayers.set(layer.id, vectorLayer)
    zoomToLayerExtent(vectorLayer)
  }
  syncLayerVisibility()
}

const runWithConcurrency = async <T,>(items: T[], concurrency: number, worker: (item: T) => Promise<void>): Promise<void> => {
  let cursor = 0
  const workerCount = Math.min(Math.max(concurrency, 1), items.length)
  await Promise.all(
    Array.from({ length: workerCount }, async () => {
      while (cursor < items.length) {
        const item = items[cursor]
        cursor += 1
        await worker(item)
      }
    }),
  )
}

const addProjectLayers = async (): Promise<void> => {
  if (!map || !isApiMode()) return
  const version = ++layerLoadVersion
  layerLoadController?.abort()
  const controller = new AbortController()
  layerLoadController = controller
  const { signal } = controller
  const activeMap = map
  const currentIds = new Set([...layerStore.layers, ...layerStore.aiLayers].map((layer) => layer.id))
  for (const [layerId, olLayer] of olLayers) {
    if (!currentIds.has(layerId)) {
      activeMap.removeLayer(olLayer)
      olLayers.delete(layerId)
    }
  }
  const visibleLayers = layerStore.layers.filter((item) => item.visible)
  const pendingVectorLayers: LayerItem[] = []
  for (const layer of visibleLayers) {
    if (signal.aborted || version !== layerLoadVersion) return
    if (olLayers.has(layer.id)) continue
    if (layer.serviceType) {
      let serviceLayer: TileLayer<TileWMS | WMTS | XYZ> | VectorTileLayer | null = null
      try {
        serviceLayer = await createServiceLayer(layer, signal)
      } catch {
        if (signal.aborted || version !== layerLoadVersion) return
      }
      if (serviceLayer) {
        activeMap.addLayer(serviceLayer)
        olLayers.set(layer.id, serviceLayer)
        continue
      }
      layerStore.setFeatureStats(layer.id, { loaded: 0, total: 0, status: 'error' })
      toolMessage.value = `图层“${layer.name}”的地图服务配置不完整，请检查服务地址或瓦片模板。`
      continue
    }
    if (layer.type === 'raster') {
      const rasterLayer = createRasterLayer(layer)
      if (!rasterLayer) {
        const baseLayer = createRegisteredBaseMap(layer)
        if (baseLayer) {
          activeMap.addLayer(baseLayer)
          olLayers.set(layer.id, baseLayer)
          layerStore.setRasterStatus(layer.id, 'loaded')
          continue
        }
        layerStore.setRasterStatus(layer.id, 'error')
        toolMessage.value = `图层“${layer.name}”只有资产登记，暂未绑定可视化 GeoTIFF。`
        continue
      }
      activeMap.addLayer(rasterLayer)
      olLayers.set(layer.id, rasterLayer)
      continue
    }
    pendingVectorLayers.push(layer)
  }

  await runWithConcurrency(pendingVectorLayers, 3, async (layer) => {
    if (signal.aborted || version !== layerLoadVersion) return
    const vectorLayer = createVectorLayer(resolveLayerStyleKey(layer), layer.id)
    if (layer.featureEndpoint) {
      layerStore.setFeatureStats(layer.id, { loaded: 0, total: 0, status: 'loading' })
      try {
        const result = await loadResultFeatures(layer, signal)
        if (signal.aborted || version !== layerLoadVersion) return
        vectorLayer.getSource()?.addFeatures(result.features)
        recordFeatureValueStats(layer, result.features)
        layerStore.setFeatureStats(layer.id, { loaded: result.features.length, total: result.total, status: 'loaded' })
      } catch {
        if (signal.aborted || version !== layerLoadVersion) return
        layerStore.setFeatureStats(layer.id, { loaded: 0, total: 0, status: 'error' })
        toolMessage.value = `图层“${layer.name}”数据加载失败，请检查服务端图层配置。`
      }
    }
    if (signal.aborted || version !== layerLoadVersion) return
    vectorLayer.setOpacity(layer.opacity ?? 1)
    activeMap.addLayer(vectorLayer)
    olLayers.set(layer.id, vectorLayer)
  })
  if (signal.aborted || version !== layerLoadVersion) return
  syncLayerVisibility()
  if (layerStore.layers.length > 0 && projectId.value) zoomToDefault()
}

const zoomToDefault = (): void => {
  if (!map) return
  if (isApiMode()) {
    const bbox = projectStore.currentProject?.bbox
    if (bbox && bbox.length === 4 && bbox.every((value) => Number.isFinite(value))) {
      const lowerLeft = fromLonLat([bbox[0], bbox[1]])
      const upperRight = fromLonLat([bbox[2], bbox[3]])
      map.getView().fit([lowerLeft[0], lowerLeft[1], upperRight[0], upperRight[1]], {
        padding: [42, 42, 42, 42],
        duration: 500,
        maxZoom: 11,
      })
      return
    }
    const extent = Array.from(olLayers.values())
      .filter((layer): layer is VectorLayer<VectorSource> => layer instanceof VectorLayer)
      .map((layer) => layer.getSource()?.getExtent())
      .find((value) => value && value.every((item) => Number.isFinite(item)))
    if (extent) {
      map.getView().fit(extent, { padding: [42, 42, 42, 42], duration: 500, maxZoom: 11 })
      return
    }
    map.getView().animate({ center: fromLonLat([0, 0]), zoom: 2, duration: 500 })
    return
  }
  const extent = new GeoJSON()
    .readGeometry(
      { type: 'Polygon', coordinates: [boundaryGeoJson.features[0].geometry.coordinates[0]] },
      { featureProjection: 'EPSG:3857' },
    )
    .getExtent()
  map.getView().fit(extent, { padding: [30, 30, 30, 30], duration: 500, maxZoom: 8 })
}

const handleFeatureClick = (event: MapBrowserEvent<PointerEvent>): void => {
  if (!map) return
  const feature = map.forEachFeatureAtPixel(event.pixel, (item) => item as Feature<Geometry>)
  if (feature) {
    const isEarthquake = feature.get('magnitude') !== undefined
    const isHazard = feature.get('danger_level') !== undefined || feature.get('scale_level') !== undefined
    const isGoldDeposit = feature.get('site_name') !== undefined || feature.get('code_list') !== undefined
    const details: Array<{ label: string; value: string }> = []
    const fields = isEarthquake
      ? [
          ['发震时间', 'event_time'],
          ['震级', 'magnitude'],
          ['深度（km）', 'depth_km'],
          ['震中', 'epicenter'],
          ['事件类型', 'event_type'],
        ]
      : isGoldDeposit
        ? [
            ['矿点名称', 'site_name'],
            ['开发状态', 'dev_stat'],
            ['矿物代码', 'code_list'],
            ['来源等级', 'grade'],
            ['经度', 'longitude'],
            ['纬度', 'latitude'],
          ]
        : isHazard
          ? [
              ['灾害类型', 'hazard_type'],
              ['规模等级', 'scale_level'],
              ['危险等级', 'danger_level'],
              ['诱发因素', 'trigger_factor'],
              ['威胁对象', 'threat_object'],
              ['受威胁人数', 'threatened_people'],
            ]
          : [
              ['名称', 'name'],
              ['道路等级', 'highway'],
              ['水系类型', 'waterway'],
              ['边界成员', 'role'],
              ['OSM 引用', 'osm_ref'],
            ]
    fields.forEach(([label, key]) => {
      const value = feature.get(key)
      if (value !== undefined && value !== null && String(value).trim() !== '') {
        details.push({ label, value: String(value) })
      }
    })
    popup.value = {
      name: isEarthquake
        ? '地震目录要素'
        : isGoldDeposit
          ? '金矿资源点'
          : isHazard
            ? '地质灾害隐患点'
            : String(feature.get('name') ?? '图层要素'),
      x: event.pixel[0],
      y: event.pixel[1],
      details,
    }
  } else {
    popup.value = null
  }
}

const zoomIn = (): void => map?.getView().setZoom((map.getView().getZoom() ?? 7) + 0.7)
const zoomOut = (): void => map?.getView().setZoom((map.getView().getZoom() ?? 7) - 0.7)
const locate = (): void => {
  if (!navigator.geolocation) {
    toolMessage.value = '当前浏览器不支持定位。'
    return
  }
  toolMessage.value = '正在获取当前位置…'
  navigator.geolocation.getCurrentPosition(
    (position) => {
      map?.getView().animate({ center: fromLonLat([position.coords.longitude, position.coords.latitude]), zoom: 12, duration: 500 })
      toolMessage.value = `已定位：${position.coords.latitude.toFixed(5)}, ${position.coords.longitude.toFixed(5)}`
    },
    () => {
      toolMessage.value = '无法获取当前位置，请检查浏览器定位权限。'
    },
    { enableHighAccuracy: false, timeout: 8000 },
  )
}
const fullscreen = async (): Promise<void> => {
  if (!mapFrame.value) return
  if (document.fullscreenElement) await document.exitFullscreen()
  else await mapFrame.value.requestFullscreen()
  await nextTick()
  map?.updateSize()
}
const toggle3d = (): void => {
  stopDrawing()
  is3d.value = !is3d.value
  toolMessage.value = is3d.value ? '已切换到 Cesium 3D 地球' : '已切换到 OpenLayers 2D 地图'
}
const formatDistance = (meters: number): string => (meters >= 1000 ? `${(meters / 1000).toFixed(2)} km` : `${meters.toFixed(1)} m`)
const formatArea = (squareMeters: number): string =>
  squareMeters >= 1_000_000 ? `${(squareMeters / 1_000_000).toFixed(2)} km²` : `${squareMeters.toFixed(1)} m²`
const stopDrawing = (): void => {
  if (drawInteraction && map) map.removeInteraction(drawInteraction)
  drawInteraction = null
  activeTool.value = null
}
const startDrawing = (type: 'LineString' | 'Polygon'): void => {
  if (!map) return
  stopDrawing()
  const isMeasure = type === 'LineString'
  activeTool.value = isMeasure ? 'measure' : 'draw'
  toolMessage.value = isMeasure ? '测量距离：在地图上连续点击，双击结束。' : '绘制兴趣区：点击添加节点，双击结束。'
  drawInteraction = new Draw({ source: drawingSource, type, stopClick: true })
  drawInteraction.on('drawend', (event: DrawEvent) => {
    const geometry = event.feature.getGeometry()
    if (!geometry) return
    if (isMeasure) {
      const distance = getLength(geometry, { projection: 'EPSG:3857' })
      event.feature.set('measureLabel', `距离 ${formatDistance(distance)}`)
      toolMessage.value = `测量完成：${formatDistance(distance)}。可继续测量。`
    } else {
      const area = getArea(geometry, { projection: 'EPSG:3857' })
      event.feature.set('measureLabel', `面积 ${formatArea(area)}`)
      toolMessage.value = `兴趣区已绘制：${formatArea(area)}。`
    }
    stopDrawing()
  })
  map.addInteraction(drawInteraction)
}
const measure = (): void => startDrawing('LineString')
const draw = (): void => startDrawing('Polygon')

onMounted(() => {
  if (!mapElement.value) return
  const tileLayer = new TileLayer({
    source: new XYZ({
      url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
      attributions: '© OpenStreetMap contributors',
      crossOrigin: 'anonymous',
    }),
    opacity: 0.24,
  })
  const scaleLine = new ScaleLine({ units: 'metric' })
  map = new OlMap({
    target: mapElement.value,
    layers: [tileLayer],
    view: new View({ center: fromLonLat([120.4, 37.4]), zoom: 7.35, minZoom: 5, maxZoom: 16 }),
    controls: [scaleLine],
  })
  drawingLayer = new VectorLayer({ source: drawingSource })
  drawingLayer.setStyle(
    (feature) =>
      new Style({
        fill: new Fill({ color: 'rgba(72, 173, 255, 0.18)' }),
        stroke: new Stroke({ color: '#63c7ff', width: 2, lineDash: [8, 5] }),
        image: new CircleStyle({ radius: 4, fill: new Fill({ color: '#63c7ff' }), stroke: new Stroke({ color: '#eef8ff', width: 1 }) }),
        text: new TextStyle({
          text: String(feature.get('measureLabel') ?? ''),
          offsetY: -18,
          fill: new Fill({ color: '#f3f9ff' }),
          stroke: new Stroke({ color: '#08213e', width: 3 }),
          font: '12px Microsoft YaHei',
        }),
      }),
  )
  map.addLayer(drawingLayer)
  if (!isApiMode()) {
    const baseBoundary = createVectorLayer('boundary', 'base-terrain')
    const faults = createVectorLayer('faults', 'fault-f1')
    const deposits = createVectorLayer('hazards', 'deposits')
    const prediction = createVectorLayer('result', 'geology')
    map.addLayer(baseBoundary)
    map.addLayer(faults)
    map.addLayer(deposits)
    map.addLayer(prediction)
    olLayers.set('base-terrain', baseBoundary)
    olLayers.set('fault-f1', faults)
    olLayers.set('deposits', deposits)
    olLayers.set('geology', prediction)
  } else void addProjectLayers()
  map.on('singleclick', (event) => handleFeatureClick(event as MapBrowserEvent<PointerEvent>))
  map.on('pointermove', (event) => {
    const [longitude, latitude] = toLonLat(event.coordinate)
    cursorCoordinate.value = `${longitude.toFixed(5)}, ${latitude.toFixed(5)}`
  })
  const updateZoom = (): void => {
    zoomLevel.value = (map?.getView().getZoom() ?? 0).toFixed(2)
  }
  map.getView().on('change:resolution', updateZoom)
  updateZoom()
  if (!isApiMode()) void addAiLayers()
  syncLayerVisibility()
  resizeObserver = new ResizeObserver(() => map?.updateSize())
  if (mapFrame.value) resizeObserver.observe(mapFrame.value)
})

watch(
  () => layerStore.layers.map((layer) => `${layer.id}:${layer.visible}:${layer.opacity ?? 1}`).join('|'),
  () => {
    void addProjectLayers()
    if (!isApiMode()) void addAiLayers()
    syncLayerVisibility()
  },
)

onBeforeUnmount(() => {
  layerLoadController?.abort()
  layerLoadController = null
  resizeObserver?.disconnect()
  resizeObserver = null
  stopDrawing()
  map?.setTarget(undefined)
  map = null
})
</script>

<template>
  <div ref="mapFrame" class="map-frame">
    <div v-if="!is3d" ref="mapElement" class="map-element" />
    <CesiumViewer v-else />
    <MapToolbar
      :active-tool="activeTool"
      :is-3d="is3d"
      @zoom-in="zoomIn"
      @zoom-out="zoomOut"
      @home="zoomToDefault"
      @locate="locate"
      @fullscreen="fullscreen"
      @measure="measure"
      @draw="draw"
      @toggle3d="toggle3d"
    />
    <div v-if="toolMessage" class="tool-message">{{ toolMessage }}<button type="button" @click="toolMessage = ''">×</button></div>
    <div v-if="visibleLegendLayers.length" class="map-legend" :class="{ collapsed: !legendOpen }" aria-label="地图图例">
      <button type="button" class="legend-toggle" :aria-expanded="legendOpen" @click="legendOpen = !legendOpen">
        <strong>图例</strong><span>{{ visibleLegendLayers.length }}</span
        ><b>{{ legendOpen ? '收起' : '展开' }}</b>
      </button>
      <div v-if="legendOpen" class="legend-items">
        <span v-for="item in visibleLegendLayers" :key="item.id" :title="item.label">
          <i :class="{ 'legend-point': item.symbol === 'point' }" :style="{ background: item.color }" /><em>{{ item.label }}</em
          ><small v-if="item.detail">{{ item.detail }}</small>
        </span>
      </div>
    </div>
    <div v-if="popup" class="feature-popup" :style="{ left: `${popup.x + 12}px`, top: `${popup.y - 18}px` }">
      <strong>{{ popup.name }}</strong>
      <span v-for="detail in popup.details" :key="detail.label">{{ detail.label }}：{{ detail.value }}</span>
    </div>
    <div class="map-title">{{ projectName }}</div>
    <div class="map-north">N</div>
    <div class="map-footer">
      <span>坐标　{{ cursorCoordinate }}</span>
      <span>缩放　{{ zoomLevel }}</span>
      <span>DEM　{{ visibleDemLoaded ? '栅格已加载' : '未显示' }}</span>
      <span>鼠标高程　{{ elevationServiceLabel }}</span>
      <span>显示 CRS　EPSG:3857</span>
      <span>数据 CRS　{{ sourceCrsLabel }}</span>
      <span>图层　{{ layerStore.layers.filter((layer) => layer.visible).length }} / {{ layerStore.layers.length }}</span>
    </div>
  </div>
</template>

<style scoped lang="scss">
.map-frame {
  position: relative;
  min-width: 0;
  min-height: 0;
  height: 100%;
  overflow: hidden;
  border: 1px solid var(--q-border);
  border-radius: var(--q-panel-radius, 10px);
  background: var(--q-bg-surface);
}
.map-element {
  position: absolute;
  inset: 0;
  filter: saturate(0.9) brightness(0.94) contrast(1.04);
}
.map-element :deep(.ol-viewport) {
  border-radius: inherit;
}
.map-title {
  position: absolute;
  top: 16px;
  left: 58px;
  max-width: min(52%, 420px);
  padding: 7px 12px;
  border: 1px solid var(--q-border);
  border-radius: 7px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface-soft);
  font-size: 14px;
  font-weight: 600;
  letter-spacing: 0.02em;
  box-shadow: var(--q-shadow-sm);
  backdrop-filter: blur(8px);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  pointer-events: none;
}
.map-north {
  position: absolute;
  right: 30px;
  bottom: 126px;
  display: grid;
  width: 38px;
  height: 38px;
  place-items: center;
  border: 1px solid var(--q-border-strong);
  border-radius: 50%;
  color: var(--q-text-on-primary);
  background: var(--q-bg-surface-soft);
  font-size: 11px;
}
.map-north::after {
  position: absolute;
  width: 3px;
  height: 22px;
  border-radius: 3px;
  background: linear-gradient(#f3f7ff 0 45%, #ee5462 45%);
  content: '';
  transform: rotate(8deg);
}
.map-frame :deep(.ol-scale-line) {
  right: 24px;
  bottom: 68px;
  left: auto;
  border: 1px solid var(--q-border-strong);
  border-radius: 3px;
  background: var(--q-bg-surface-soft);
}
.map-frame :deep(.ol-scale-line-inner) {
  border-color: var(--q-text-primary);
  color: var(--q-text-primary);
  font-size: 10px;
}
.map-footer {
  position: absolute;
  right: 12px;
  bottom: 12px;
  left: 12px;
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 12px;
  min-width: 0;
  min-height: 34px;
  padding: 0 12px;
  border: 1px solid var(--q-border);
  border-radius: 6px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface-soft);
  font-size: 11px;
  backdrop-filter: blur(8px);
}
.map-footer span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.map-footer span:last-child {
  margin-left: auto;
}
.feature-popup {
  position: absolute;
  z-index: 6;
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 130px;
  padding: 8px 10px;
  border: 1px solid var(--q-primary-hover);
  border-radius: 6px;
  color: var(--q-text-primary);
  background: var(--q-popover-bg);
  box-shadow: var(--q-shadow-md);
  pointer-events: none;
}
.feature-popup span {
  color: var(--q-text-secondary);
  font-size: 11px;
}
.map-legend {
  position: absolute;
  top: 18px;
  right: 18px;
  z-index: 5;
  display: flex;
  max-height: min(40%, 260px);
  flex-direction: column;
  gap: 6px;
  min-width: 156px;
  max-width: min(260px, calc(100% - 36px));
  overflow: hidden;
  padding: 10px 12px;
  border: 1px solid var(--q-border-strong);
  border-radius: 7px;
  color: var(--q-text-primary);
  background: var(--q-bg-surface-soft);
  font-size: 11px;
  backdrop-filter: blur(8px);
}
.map-legend strong {
  color: var(--q-text-primary);
  font-size: 12px;
}
.legend-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0;
  border: 0;
  color: var(--q-text-primary);
  background: transparent;
  cursor: pointer;
  text-align: left;
}
.legend-toggle strong {
  flex: 1;
}
.legend-toggle span {
  padding: 1px 5px;
  border-radius: 8px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: 10px;
}
.legend-toggle b {
  color: var(--q-primary-hover);
  font-size: 10px;
  font-weight: 500;
}
.legend-items {
  display: flex;
  max-height: min(34vh, 220px);
  flex-direction: column;
  gap: 6px;
  margin-top: 8px;
  overflow-y: auto;
  overflow-x: hidden;
}
.legend-items span {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 6px;
}
.legend-items em {
  min-width: 0;
  overflow: hidden;
  color: var(--q-text-primary);
  font-style: normal;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.legend-items i {
  display: inline-block;
  width: 12px;
  height: 4px;
  border-radius: 3px;
  box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.5);
}
.legend-items i.legend-point {
  width: 9px;
  height: 9px;
  border-radius: 50%;
}
.legend-items small {
  margin-left: auto;
  color: var(--q-text-secondary);
  font-size: 10px;
}
@media (max-width: 1366px) {
  .map-footer {
    font-size: 10px;
  }
  .map-footer span:nth-child(2),
  .map-footer span:nth-child(4),
  .map-footer span:nth-child(5) {
    display: none;
  }
}
@media (max-width: 900px) {
  .map-title {
    top: 12px;
    left: 50px;
    max-width: 46%;
    font-size: 12px;
  }
  .map-legend {
    top: 12px;
    right: 12px;
    max-width: 46%;
  }
  .map-footer {
    right: 8px;
    bottom: 8px;
    left: 8px;
    gap: 8px;
    padding: 0 8px;
    font-size: 10px;
  }
  .map-footer span:nth-child(3),
  .map-footer span:nth-child(6) {
    display: none;
  }
}
</style>
