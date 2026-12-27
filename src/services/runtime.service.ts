import axios from 'axios'
import { apiBaseUrl, apiGet, apiPost, assertApiRuntimeConfig, isApiMode } from '@/api/client'

export type ReadinessStatus = 'ready' | 'degraded' | 'unavailable' | 'disabled' | 'unknown'

export interface RuntimeReadinessItem {
  runtime_id: string
  status: ReadinessStatus
  required_capabilities: string[]
  selected_route?: string | null
  missing_capabilities: string[]
  reason: string
  required_for_platform: boolean
  checked_at: string
}

export interface RuntimeCapability {
  capability_id: string
  scope_type: 'process' | 'worker' | 'queue' | 'runtime' | 'service'
  scope_id: string
  status: 'available' | 'unavailable' | 'not_applicable' | 'unknown' | 'disabled'
  version?: string | null
  details: Record<string, unknown>
  last_checked_at: string
  optional: boolean
  required_for_platform: boolean
}

export interface RuntimeWorker {
  worker_name: string
  queue: string
  heartbeat: boolean
  status: 'ready' | 'unavailable' | 'unknown'
  capabilities: RuntimeCapability[]
  health: Record<string, unknown>
  reason?: string | null
  last_probe_at?: string | null
}

export interface RuntimeDiagnostics {
  status: 'ready' | 'not_ready' | 'unknown'
  readiness_contract_version: string
  platform: { status: ReadinessStatus; reason: string }
  runtimes: Record<string, RuntimeReadinessItem>
  workers: RuntimeWorker[]
  capabilities: RuntimeCapability[]
  capability_snapshot_checked_at?: string | null
}

export interface RunGovernanceSnapshot {
  checked_at: string
  lease_seconds: number
  workflow_active: number
  workflow_expired: number
  task_active: number
  task_expired: number
  expired_confirmation_present: boolean
}

export interface RunReconcileResult {
  checked_at: string
  dry_run: boolean
  workflow_active: number
  workflow_expired: number
  workflow_recovered: number
  node_expired: number
  task_active: number
  task_expired: number
  confirmation_expired: number
}

const readinessUrl = (): string => {
  assertApiRuntimeConfig()
  return apiBaseUrl.endsWith('/api/v1') ? `${apiBaseUrl.slice(0, -7)}/ready` : `${apiBaseUrl}/ready`
}

export async function getRuntimeDiagnostics(): Promise<RuntimeDiagnostics> {
  if (!isApiMode()) {
    return {
      status: 'unknown',
      readiness_contract_version: 'stage9.5.v1',
      platform: { status: 'unknown', reason: '当前为本地预览模式，未连接后端 Runtime' },
      runtimes: {},
      workers: [],
      capabilities: [],
    }
  }
  try {
    const response = await axios.get<RuntimeDiagnostics>(readinessUrl(), { timeout: 30000, validateStatus: () => true })
    return response.data
  } catch (error: unknown) {
    throw new Error(axios.isAxiosError(error) ? error.message : 'Runtime 诊断请求失败', { cause: error })
  }
}

export async function getRunGovernance(): Promise<RunGovernanceSnapshot> {
  return apiGet<RunGovernanceSnapshot>('/system/run-governance')
}

export async function reconcileRuns(dryRun: boolean): Promise<RunReconcileResult> {
  return apiPost<RunReconcileResult, { dry_run: boolean }>('/system/run-governance/reconcile', {
    dry_run: dryRun,
  })
}
