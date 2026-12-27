import { apiGet, isApiMode } from '@/api/client'

export interface StorageSummary {
  usedBytes: number
  capacityBytes: number | null
  usagePercent: number | null
  status: 'measured_only' | 'capacity_configured' | 'unavailable'
  usedLabel: string
  capacityLabel: string | null
  measurementBasis: string
}

interface ApiStorageSummary {
  used_bytes: number
  capacity_bytes: number | null
  usage_percent: number | null
  status: 'measured_only' | 'capacity_configured'
  measurement_basis: string
}

const formatBytes = (value: number | null): string | null => {
  if (value === null) return null
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`
  return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`
}

export async function getStorageSummary(projectId?: string): Promise<StorageSummary> {
  if (!isApiMode())
    return {
      usedBytes: 0,
      capacityBytes: null,
      usagePercent: null,
      status: 'unavailable',
      usedLabel: '—',
      capacityLabel: null,
      measurementBasis: '当前为本地预览模式，未读取服务端容量',
    }
  const data = await apiGet<ApiStorageSummary>('/storage/summary', { params: projectId ? { project_id: projectId } : undefined })
  return {
    usedBytes: data.used_bytes,
    capacityBytes: data.capacity_bytes,
    usagePercent: data.usage_percent,
    status: data.status,
    usedLabel: formatBytes(data.used_bytes) ?? '—',
    capacityLabel: formatBytes(data.capacity_bytes),
    measurementBasis: data.measurement_basis,
  }
}
