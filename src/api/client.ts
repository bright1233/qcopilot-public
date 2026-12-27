import axios, { type AxiosRequestConfig } from 'axios'
import { clearAuthSession, getAccessToken } from '@/services/auth.storage'
import { notifyAuthExpired } from '@/services/auth-events'
import { getActiveProjectId } from '@/services/project-context'

export type ApiMode = 'mock' | 'api'

export interface ApiEnvelope<T> {
  code: number
  message: string
  data: T
  request_id: string
}

export class ApiRequestError extends Error {
  constructor(
    message: string,
    public readonly status?: number,
    public readonly code?: number | string,
    public readonly requestId?: string,
    public readonly details?: unknown,
    public readonly traceId?: string,
  ) {
    super(message)
    this.name = 'ApiRequestError'
  }
}

export function getApiErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError) {
    if (error.requestId && error.traceId) return `${error.message}（请求 ID：${error.requestId}，Trace ID：${error.traceId}）`
    if (error.requestId) return `${error.message}（请求 ID：${error.requestId}）`
    return error.traceId ? `${error.message}（Trace ID：${error.traceId}）` : error.message
  }
  return error instanceof Error ? error.message : fallback
}

const configuredApiMode = String(import.meta.env.VITE_API_MODE ?? '')
  .trim()
  .toLowerCase()
const configuredApiBaseUrl = String(import.meta.env.VITE_API_BASE_URL ?? '')
  .trim()
  .replace(/\/$/u, '')
const demoModeAllowed =
  String(import.meta.env.VITE_ALLOW_DEMO_MODE ?? '')
    .trim()
    .toLowerCase() === 'true'
const demoModeBlockedInProduction = import.meta.env.PROD && configuredApiMode === 'mock' && !demoModeAllowed

// Production is fail-closed: only an explicit `mock` value enables demo data.
// Missing or invalid values stay in API mode and expose a configuration error
// instead of silently presenting a fake application.
export const apiMode: ApiMode = configuredApiMode === 'mock' && !demoModeBlockedInProduction ? 'mock' : 'api'
export const apiBaseUrl = configuredApiBaseUrl

export function absoluteApiUrl(path: string): string {
  if (/^https?:\/\//u.test(path)) return path
  const root = apiBaseUrl.replace(/\/api\/v1$/u, '')
  return `${root}${path.startsWith('/') ? path : `/${path}`}`
}
export const apiRuntimeConfigError: string | null = demoModeBlockedInProduction
  ? '生产构建禁止使用 Mock 数据；如需演示模式，必须显式设置 VITE_ALLOW_DEMO_MODE=true。'
  : configuredApiMode && !['api', 'mock'].includes(configuredApiMode)
    ? `VITE_API_MODE 配置无效：${configuredApiMode}，只能是 api 或 mock。`
    : apiMode === 'api' && !configuredApiBaseUrl
      ? 'VITE_API_BASE_URL 未配置，生产 API 模式已停止请求。'
      : apiMode === 'api' && !/^https?:\/\//u.test(configuredApiBaseUrl)
        ? 'VITE_API_BASE_URL 必须是 http:// 或 https:// 地址。'
        : null

export function assertApiRuntimeConfig(): void {
  if (apiRuntimeConfigError) throw new Error(apiRuntimeConfigError)
}

export function assertProjectContext(projectId: string | null | undefined): asserts projectId is string {
  if (!projectId?.trim()) throw new Error('missing_project_context：请先选择当前项目。')
}

export function apiRequestHeaders(extra: Record<string, string> = {}): Record<string, string> {
  assertApiRuntimeConfig()
  const token = getAccessToken()
  const projectId = getActiveProjectId()
  return {
    ...extra,
    'X-Request-ID': apiRequestId(),
    'X-Trace-ID': apiTraceId(),
    ...(projectId ? { 'X-Project-Id': projectId } : {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  }
}

export const isApiMode = (): boolean => apiMode === 'api'

export const apiClient = axios.create({ baseURL: apiBaseUrl || undefined, timeout: 10000, headers: { 'Content-Type': 'application/json' } })

apiClient.interceptors.request.use((config) => {
  assertApiRuntimeConfig()
  config.headers = config.headers ?? {}
  config.headers['X-Request-ID'] = `req_${Date.now()}_${Math.random().toString(16).slice(2)}`
  config.headers['X-Trace-ID'] = `trace_${Date.now()}_${Math.random().toString(16).slice(2)}`
  const token = getAccessToken()
  if (token) config.headers.Authorization = `Bearer ${token}`
  const projectId = getActiveProjectId()
  if (projectId) config.headers['X-Project-Id'] = projectId
  return config
})

apiClient.interceptors.response.use(
  (response) => response,
  (error: unknown) => {
    if (axios.isAxiosError(error) && error.response?.status === 401) {
      clearAuthSession()
      notifyAuthExpired()
    }
    if (axios.isAxiosError(error)) {
      const payload = error.response?.data as Record<string, unknown> | undefined
      const status = error.response?.status
      const message = String(payload?.message ?? (status ? `API 请求失败（HTTP ${status}）` : `无法连接 QCopilot API：${error.message}`))
      const requestId = String(payload?.request_id ?? error.response?.headers?.['x-request-id'] ?? '') || undefined
      const traceId = String(payload?.trace_id ?? error.response?.headers?.['x-trace-id'] ?? '') || undefined
      return Promise.reject(
        new ApiRequestError(message, status, payload?.code as number | string | undefined, requestId, payload?.detail, traceId),
      )
    }
    return Promise.reject(new ApiRequestError('API 请求失败'))
  },
)

const fetchError = async (response: Response): Promise<ApiRequestError> => {
  let payload: Record<string, unknown> | undefined
  try {
    payload = (await response.clone().json()) as Record<string, unknown>
  } catch {
    payload = undefined
  }
  if (response.status === 401) {
    clearAuthSession()
    notifyAuthExpired()
  }
  const requestId = String(payload?.request_id ?? response.headers.get('x-request-id') ?? '') || undefined
  const traceId = String(payload?.trace_id ?? response.headers.get('x-trace-id') ?? '') || undefined
  const message = String(payload?.message ?? `API 请求失败（HTTP ${response.status}）`)
  return new ApiRequestError(message, response.status, payload?.code as number | string | undefined, requestId, payload?.detail, traceId)
}

export async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  assertApiRuntimeConfig()
  const headers = new Headers(init.headers)
  for (const [key, value] of Object.entries(apiRequestHeaders())) {
    if (!headers.has(key)) headers.set(key, value)
  }
  const response = await fetch(input, { ...init, headers })
  if (!response.ok) throw await fetchError(response)
  return response
}

export async function apiGet<T>(url: string, config?: AxiosRequestConfig): Promise<T> {
  const response = await apiClient.get<ApiEnvelope<T>>(url, config)
  if (response.data.code !== 0)
    throw new ApiRequestError(response.data.message, response.status, response.data.code, response.data.request_id)
  return response.data.data
}

export async function apiPost<T, B>(url: string, body: B, config?: AxiosRequestConfig): Promise<T> {
  const response = await apiClient.post<ApiEnvelope<T>>(url, body, config)
  if (response.data.code !== 0)
    throw new ApiRequestError(response.data.message, response.status, response.data.code, response.data.request_id)
  return response.data.data
}

export async function apiUpload<T>(url: string, file: File, fieldName = 'file'): Promise<T> {
  const form = new FormData()
  form.append(fieldName, file, file.name)
  const response = await apiClient.post<ApiEnvelope<T>>(url, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  if (response.data.code !== 0)
    throw new ApiRequestError(response.data.message, response.status, response.data.code, response.data.request_id)
  return response.data.data
}

export async function apiPatch<T, B>(url: string, body: B, config?: AxiosRequestConfig): Promise<T> {
  const response = await apiClient.patch<ApiEnvelope<T>>(url, body, config)
  if (response.data.code !== 0)
    throw new ApiRequestError(response.data.message, response.status, response.data.code, response.data.request_id)
  return response.data.data
}

export async function apiPut<T, B>(url: string, body: B, config?: AxiosRequestConfig): Promise<T> {
  const response = await apiClient.put<ApiEnvelope<T>>(url, body, config)
  if (response.data.code !== 0)
    throw new ApiRequestError(response.data.message, response.status, response.data.code, response.data.request_id)
  return response.data.data
}

export async function apiDelete<T>(url: string, config?: AxiosRequestConfig): Promise<T> {
  const response = await apiClient.delete<ApiEnvelope<T>>(url, config)
  if (response.data.code !== 0)
    throw new ApiRequestError(response.data.message, response.status, response.data.code, response.data.request_id)
  return response.data.data
}

export const apiRequestId = (): string => `req_${Date.now()}_${Math.random().toString(16).slice(2)}`
export const apiTraceId = (): string => `trace_${Date.now()}_${Math.random().toString(16).slice(2)}`
