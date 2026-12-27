import type { LayerItem } from '@/types'

export type LayerStyleKey =
  'hazards' | 'earthquakes' | 'roads' | 'waterways' | 'boundary' | 'faults' | 'result' | 'gold_deposits' | 'generic'

type LayerLike = Pick<LayerItem, 'id' | 'name' | 'category' | 'type' | 'isAi' | 'featureKey' | 'styleKey'>

const layerText = (layer: LayerLike): string => `${layer.id} ${layer.name} ${layer.category ?? ''}`.toLowerCase()

export const resolveLayerStyleKey = (layer: LayerLike): LayerStyleKey => {
  const text = layerText(layer)
  if (layer.styleKey) return layer.styleKey
  if (layer.isAi || layer.type === 'result' || layer.featureKey === 'prediction') return 'result'
  if (text.includes('earthquake') || text.includes('地震')) return 'earthquakes'
  if (text.includes('gold') || text.includes('金矿') || text.includes('找矿') || layer.featureKey === 'gold_deposits')
    return 'gold_deposits'
  if (
    text.includes('hazard') ||
    text.includes('隐患') ||
    text.includes('滑坡') ||
    text.includes('地质灾害') ||
    layer.featureKey === 'deposits'
  )
    return 'hazards'
  if (text.includes('road') || text.includes('道路') || text.includes('交通')) return 'roads'
  if (text.includes('water') || text.includes('水系') || text.includes('河流')) return 'waterways'
  if (text.includes('fault') || text.includes('断层')) return 'faults'
  if (text.includes('boundary') || text.includes('边界') || text.includes('行政')) return 'boundary'
  if (layer.featureKey === 'faults') return 'faults'
  if (layer.featureKey === 'boundary') return 'boundary'
  return 'generic'
}

export type HazardLevel = 'small' | 'medium' | 'large' | 'unknown'

export const resolveHazardLevel = (value: unknown): HazardLevel => {
  const normalized = String(value ?? '')
    .trim()
    .toLowerCase()
  if (normalized.includes('大型') || normalized.includes('high') || normalized === '高') return 'large'
  if (normalized.includes('中型') || normalized.includes('medium') || normalized === '中') return 'medium'
  if (normalized.includes('小型') || normalized.includes('low') || normalized === '低') return 'small'
  return 'unknown'
}

export const hazardLevelColor = (value: unknown): string => {
  switch (resolveHazardLevel(value)) {
    case 'small':
      return '#22C55E'
    case 'medium':
      return '#F59E0B'
    case 'large':
      return '#EF4444'
    default:
      return '#94A3B8'
  }
}

export const layerColor = (layer: LayerLike): string => {
  if (layer.type === 'raster') {
    const text = layerText(layer)
    if (text.includes('slope') || text.includes('坡度')) return '#f97316'
    if (text.includes('aspect') || text.includes('坡向')) return '#22c55e'
    if (text.includes('relief') || text.includes('起伏')) return '#a16207'
    return '#facc15'
  }
  switch (resolveLayerStyleKey(layer)) {
    case 'hazards':
      return '#ef4444'
    case 'earthquakes':
      return '#a855f7'
    case 'gold_deposits':
      return '#f59e0b'
    case 'roads':
      return '#f59e0b'
    case 'waterways':
      return '#22d3ee'
    case 'boundary':
      return '#f8fafc'
    case 'faults':
      return '#fb7185'
    case 'result':
      return '#c084fc'
    default:
      return '#60a5fa'
  }
}

export const layerStyleLabel = (layer: LayerLike): string => {
  switch (resolveLayerStyleKey(layer)) {
    case 'hazards':
      return '隐患点'
    case 'earthquakes':
      return '地震'
    case 'gold_deposits':
      return '金矿点'
    case 'roads':
      return '道路'
    case 'waterways':
      return '水系'
    case 'boundary':
      return '行政边界'
    case 'faults':
      return '断层'
    case 'result':
      return '分析结果'
    default:
      return '其他矢量'
  }
}

export const rasterStyleLabel = (layer: Pick<LayerItem, 'id' | 'name' | 'category' | 'type'>): string => {
  const text = `${layer.id} ${layer.name} ${layer.category ?? ''}`.toLowerCase()
  if (text.includes('slope') || text.includes('坡度')) return '坡度色带'
  if (text.includes('aspect') || text.includes('坡向')) return '坡向色带'
  if (text.includes('relief') || text.includes('起伏')) return '起伏度色带'
  if (text.includes('elevation') || text.includes('dem') || text.includes('高程')) return '高程色带'
  return '栅格专题'
}
