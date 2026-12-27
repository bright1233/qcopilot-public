import type { LayerItem } from '@/types'

export const mockLayers: LayerItem[] = [
  { id: 'base-terrain', name: '地形晕渲', category: '基础图层', type: 'raster', visible: true, color: '#7bb3df', featureKey: 'boundary' },
  { id: 'base-satellite', name: '影像底图（卫星）', category: '基础图层', type: 'raster', visible: false, color: '#5486b7' },
  { id: 'admin-county', name: '县级行政区划', category: '行政区划', type: 'vector', visible: true, color: '#8fa8c2' },
  { id: 'geology', name: '岩浆岩分布', category: '地质图层', type: 'vector', visible: true, color: '#efab3b', featureKey: 'prediction' },
  { id: 'geophysics', name: '重力异常', category: '地球物理', type: 'raster', visible: true, color: '#c264d8' },
  { id: 'geochemistry', name: '地球化学点', category: '地球化学', type: 'point', visible: true, color: '#f3c84b', featureKey: 'deposits' },
  { id: 'fault-f1', name: '断层（F1级）', category: '断层', type: 'vector', visible: true, color: '#e3595b', featureKey: 'faults' },
  { id: 'fault-f2', name: '断层（F2级）', category: '断层', type: 'vector', visible: true, color: '#f2c94c' },
  { id: 'deposits', name: '金矿床（已知）', category: '矿床', type: 'point', visible: true, color: '#ffd166', featureKey: 'deposits' },
  { id: 'remote-sensing', name: 'Sentinel-2 2023', category: '遥感影像', type: 'raster', visible: false, color: '#61d6cc' },
]
