import { apiMode, apiPost } from '@/api/client'
import type { DataQueryPlanResponse, DataQueryRequest, DataQueryResultResponse } from '@/services/data-query.service'

export type DataQueryProvider = {
  plan: (request: DataQueryRequest) => Promise<DataQueryPlanResponse>
  execute: (request: DataQueryRequest, planHash: string) => Promise<DataQueryResultResponse>
}

const apiProvider: DataQueryProvider = {
  plan: (request) => apiPost<DataQueryPlanResponse, DataQueryRequest>('/data-query/plan', request),
  execute: (request, planHash) =>
    apiPost<DataQueryResultResponse, DataQueryRequest & { confirm: true; confirmed_plan_hash: string }>('/data-query/execute', {
      ...request,
      confirm: true,
      confirmed_plan_hash: planHash,
    }),
}

const mockOnlyError = (operation: string): Promise<never> => Promise.reject(new Error(`智能问数${operation}需要 API 模式`))

const mockProvider: DataQueryProvider = {
  plan: () => mockOnlyError('计划'),
  execute: () => mockOnlyError('执行'),
}

/** Select the data-query transport once during bootstrap. */
export const dataQueryProvider: DataQueryProvider = apiMode === 'api' ? apiProvider : mockProvider
