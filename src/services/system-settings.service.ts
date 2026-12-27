import { apiGet, apiPatch, isApiMode } from '@/api/client'

export interface SystemSettingsView {
  values: { task_status_bar_enabled: boolean; autosave_interval_seconds: number; dangerous_confirmation_mode: 'mandatory' | 'policy' }
  scope: string
  sensitive_fields: string[]
}

export async function getSystemSettings(): Promise<SystemSettingsView> {
  if (!isApiMode()) throw new Error('系统设置需要 API 模式')
  return apiGet<SystemSettingsView>('/system/settings')
}

export async function updateSystemSettings(values: Partial<SystemSettingsView['values']>): Promise<SystemSettingsView> {
  if (!isApiMode()) throw new Error('系统设置需要 API 模式')
  return apiPatch<SystemSettingsView, { values: Partial<SystemSettingsView['values']> }>('/system/settings', { values })
}
