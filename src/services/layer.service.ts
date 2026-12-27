import { apiGet, apiPatch, isApiMode } from '@/api/client'
import { mockLayers } from '@/mock/layers'
import type { LayerItem } from '@/types'
import { layerColor } from '@/utils/layerStyle'

interface ApiLayer {
  id: string
  name: string
  type: LayerItem['type'] | string
  geometry_type?: string | null
  visible: boolean
  opacity?: number
  source?: string
  category?: string
  is_ai?: boolean
  feature_endpoint?: string | null
  feature_key?: string | null
  raster_endpoint?: string | null
  style_key?: LayerItem['styleKey']
  style_config?: Record<string, unknown>
  legend_config?: Record<string, unknown>
  feature_total?: number | null
  data_status?: string
  source_ref?: string | null
  raster_statistics?: Record<string, unknown> | null
  color_ramp?: string | null
  source_crs?: string | null
  project_id?: string | null
  source_type?: string | null
  source_description?: string | null
  bounds?: number[] | null
  status?: string
  degraded?: boolean
  degraded_reason?: string | null
  elevation_status?: LayerItem['elevationStatus']
  service_type?: LayerItem['serviceType'] | null
  service_url?: string | null
  service_layers?: string | null
  service_params?: Record<string, string | number | boolean>
  service_matrix_set?: string | null
  service_format?: string | null
  service_style?: string | null
  artifact_id?: string | null
  workflow_id?: string | null
  workflow_run_id?: string | null
  output_level?: 'intermediate' | 'final' | null
  is_final?: boolean | null
}

interface ApiLayerTree {
  groups: Array<{ id: string; name: string; children: ApiLayer[] }>
}

export async function getProjectLayers(projectId: string): Promise<LayerItem[]> {
  if (!isApiMode()) return [...mockLayers]
  const tree = await apiGet<ApiLayerTree>(`/projects/${projectId}/layers`)
  return tree.groups.flatMap((group) =>
    group.children.map((layer) => ({
      id: layer.id,
      name: layer.name,
      category: layer.category ?? group.name,
      type: (layer.type === 'point'
        ? 'point'
        : layer.type === 'raster'
          ? 'raster'
          : layer.is_ai
            ? 'result'
            : 'vector') as LayerItem['type'],
      visible: layer.visible,
      opacity: layer.opacity,
      isAi: layer.is_ai,
      featureKey: layer.feature_key as LayerItem['featureKey'],
      geometryType: layer.geometry_type ?? undefined,
      color: layerColor({
        id: layer.id,
        name: layer.name,
        category: layer.category ?? group.name,
        type: layer.type as LayerItem['type'],
        isAi: layer.is_ai,
        featureKey: layer.feature_key as LayerItem['featureKey'],
        styleKey: layer.style_key,
      }),
      featureEndpoint: layer.feature_endpoint ?? undefined,
      rasterEndpoint: layer.raster_endpoint ?? undefined,
      styleKey: layer.style_key,
      styleConfig: layer.style_config,
      legendConfig: layer.legend_config,
      featureTotal: layer.feature_total ?? undefined,
      dataStatus: layer.data_status,
      sourceRef: layer.source_ref ?? undefined,
      rasterStatistics: layer.raster_statistics ?? undefined,
      colorRamp: layer.color_ramp ?? undefined,
      sourceCrs: layer.source_crs ?? undefined,
      projectId: layer.project_id ?? undefined,
      sourceType: layer.source_type ?? undefined,
      sourceDescription: layer.source_description ?? undefined,
      bounds: layer.bounds ?? undefined,
      status: layer.status,
      degraded: layer.degraded ?? false,
      degradedReason: layer.degraded_reason ?? undefined,
      elevationStatus: layer.elevation_status,
      serviceType: layer.service_type ?? undefined,
      serviceUrl: layer.service_url ?? undefined,
      serviceLayers: layer.service_layers ?? undefined,
      serviceParams: layer.service_params,
      serviceMatrixSet: layer.service_matrix_set ?? undefined,
      serviceFormat: layer.service_format ?? undefined,
      serviceStyle: layer.service_style ?? undefined,
      resultId: layer.artifact_id ?? undefined,
    })),
  )
}

export async function updateProjectLayer(
  projectId: string,
  layerId: string,
  changes: { visible?: boolean; opacity?: number },
): Promise<LayerItem> {
  if (!isApiMode()) return { ...(await getProjectLayers(projectId)).find((layer) => layer.id === layerId)!, ...changes }
  const layer = await apiPatch<ApiLayer, typeof changes>(`/projects/${projectId}/layers/${layerId}`, changes)
  return {
    id: layer.id,
    name: layer.name,
    category: layer.category ?? '项目图层',
    type: (layer.type === 'point' ? 'point' : layer.type === 'raster' ? 'raster' : layer.is_ai ? 'result' : 'vector') as LayerItem['type'],
    visible: layer.visible,
    opacity: layer.opacity,
    color: layerColor({
      id: layer.id,
      name: layer.name,
      category: layer.category ?? '项目图层',
      type: layer.type as LayerItem['type'],
      isAi: layer.is_ai,
      featureKey: layer.feature_key as LayerItem['featureKey'],
      styleKey: layer.style_key,
    }),
    isAi: layer.is_ai,
    featureKey: layer.feature_key as LayerItem['featureKey'],
    geometryType: layer.geometry_type ?? undefined,
    featureEndpoint: layer.feature_endpoint ?? undefined,
    rasterEndpoint: layer.raster_endpoint ?? undefined,
    styleKey: layer.style_key,
    styleConfig: layer.style_config,
    legendConfig: layer.legend_config,
    featureTotal: layer.feature_total ?? undefined,
    dataStatus: layer.data_status,
    sourceRef: layer.source_ref ?? undefined,
    rasterStatistics: layer.raster_statistics ?? undefined,
    colorRamp: layer.color_ramp ?? undefined,
    sourceCrs: layer.source_crs ?? undefined,
    projectId: layer.project_id ?? undefined,
    sourceType: layer.source_type ?? undefined,
    sourceDescription: layer.source_description ?? undefined,
    bounds: layer.bounds ?? undefined,
    status: layer.status,
    degraded: layer.degraded ?? false,
    degradedReason: layer.degraded_reason ?? undefined,
    elevationStatus: layer.elevation_status,
    serviceType: layer.service_type ?? undefined,
    serviceUrl: layer.service_url ?? undefined,
    serviceLayers: layer.service_layers ?? undefined,
    serviceParams: layer.service_params,
    serviceMatrixSet: layer.service_matrix_set ?? undefined,
    serviceFormat: layer.service_format ?? undefined,
    serviceStyle: layer.service_style ?? undefined,
    resultId: layer.artifact_id ?? undefined,
  }
}
