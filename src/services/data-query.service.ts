import { dataQueryProvider } from '@/bootstrap/data-query'

export interface DataQueryRequest {
  message: string
  project_id: string
  data_source_id?: string
  map_extent?: Record<string, unknown>
  selected_layers?: string[]
  visible_layers?: string[]
  metadata?: Record<string, unknown>
  plan_override?: Record<string, unknown>
}

export interface DataQueryPlanResponse {
  status: 'ready' | 'waiting_user'
  question?: string
  requires_confirmation?: boolean
  plan_hash?: string
  query_type?: string
  message?: string
  intent?: Record<string, unknown>
  resolved?: Record<string, unknown>
  plan?: Record<string, unknown>
  sql?: {
    sql?: string
    params?: Record<string, unknown>
    referenced_tables?: string[]
    referenced_columns?: string[]
    generated_by?: string
  }
  plan_errors?: string[]
}

export interface DataQueryResultResponse extends Omit<DataQueryPlanResponse, 'status'> {
  status: 'completed' | 'waiting_user'
  result_id?: string
  total_returned?: number
  columns?: Array<Record<string, unknown>>
  rows?: Array<Record<string, unknown>>
  statistics?: Record<string, unknown>
  spatial?: Record<string, unknown> | null
  layer?: Record<string, unknown>
  query_plan?: Record<string, unknown>
}

export async function planDataQuery(request: DataQueryRequest): Promise<DataQueryPlanResponse> {
  return dataQueryProvider.plan(request)
}

export async function executeDataQuery(request: DataQueryRequest, planHash: string): Promise<DataQueryResultResponse> {
  return dataQueryProvider.execute(request, planHash)
}
