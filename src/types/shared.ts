export interface Project {
  id: string
  name: string
  type: string
  description: string
  status: '进行中' | '已完成' | '草稿' | '已归档'
  updatedAt: string
  memberCount: number
  color: string
  bbox?: [number, number, number, number]
}

export interface LayerItem {
  id: string
  name: string
  category: string
  type: 'vector' | 'raster' | 'point' | 'result'
  visible: boolean
  opacity?: number
  color: string
  isAi?: boolean
  geometryType?: string
  featureKey?: 'boundary' | 'faults' | 'deposits' | 'gold_deposits' | 'prediction'
  resultId?: string
  featureEndpoint?: string
  rasterEndpoint?: string
  styleKey?: 'hazards' | 'earthquakes' | 'roads' | 'waterways' | 'boundary' | 'faults' | 'result' | 'gold_deposits' | 'generic'
  styleConfig?: Record<string, unknown>
  legendConfig?: Record<string, unknown>
  featureTotal?: number
  dataStatus?: string
  sourceRef?: string
  rasterStatistics?: Record<string, unknown>
  colorRamp?: string
  sourceCrs?: string
  projectId?: string
  sourceType?: string
  sourceDescription?: string
  bounds?: number[]
  status?: string
  degraded?: boolean
  degradedReason?: string
  elevationStatus?: 'available' | 'unconfigured' | 'unavailable'
  serviceType?: 'wms' | 'wmts' | 'xyz' | 'vector_tile'
  serviceUrl?: string
  serviceLayers?: string
  serviceParams?: Record<string, string | number | boolean>
  serviceMatrixSet?: string
  serviceFormat?: string
  serviceStyle?: string
}

export type LayerLoadStatus = 'loading' | 'loaded' | 'error'

export interface LayerFeatureStats {
  loaded: number
  total: number
  status: LayerLoadStatus
}

export interface MockFeatureCollection {
  type: 'FeatureCollection'
  features: Array<{
    type: 'Feature'
    properties: Record<string, string | number>
    geometry: {
      type: 'Polygon' | 'LineString' | 'Point'
      coordinates: number[] | number[][] | number[][][]
    }
  }>
}
