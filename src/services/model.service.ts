import { apiGet, apiPost, isApiMode } from '@/api/client'

export interface ModelProviderView {
  name: string
  configured: boolean
  base_url?: string
  api_key_configured?: boolean
}
export interface ModelRoleView {
  provider: string
  model: string
  fallback_provider?: string | null
  fallback_model?: string | null
}
export interface ModelConfigView {
  providers: ModelProviderView[]
  roles: Record<string, ModelRoleView>
  retry: { max_retries: number; fallback_enabled: boolean }
}
export interface ModelTestResult {
  provider: string
  model: string
  status: string
  reachable: boolean
  latency_ms: number
  reason?: string
}

export async function getModelConfig(): Promise<ModelConfigView> {
  if (!isApiMode()) return { providers: [], roles: {}, retry: { max_retries: 0, fallback_enabled: false } }
  return apiGet<ModelConfigView>('/agent/models/config')
}

export async function testModelProvider(provider: string, role = 'chat'): Promise<ModelTestResult> {
  if (!isApiMode()) throw new Error('模型测试需要 API 模式')
  return apiPost<ModelTestResult, { provider: string; role: string }>('/agent/models/test', { provider, role })
}
