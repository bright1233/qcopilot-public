import { apiGet, apiMode, apiPost } from '@/api/client'
import type { ReportEvent, ReportRunDetail } from '@/types'

export interface ReportRunRequest {
  reportType: string
  templateId: string
  templateVersion?: number
  projectId: string
  title?: string
  userRequest: string
  availableSources?: string[]
  availableArtifacts?: string[]
  availableTables?: string[]
}

export interface ReportPlanResponse {
  planId: string
  reportType: string
  templateId: string
  templateVersion: number
  title: string
  sections: Array<{
    sectionKey: string
    title: string
    level: number
    orderIndex: number
    generationMode: string
    dependsOn: string[]
    requiredSources: string[]
    requiredArtifacts: string[]
    requiredTables: string[]
  }>
  missingRequirements: Array<{ requirementId: string; sectionKey: string; message: string; resolution: string }>
  generationOrder: string[]
}

export interface ReportExecutionProvider {
  plan(request: ReportRunRequest): Promise<ReportPlanResponse>
  generate(payload: { planId: string; projectId: string; reportId?: string; packages?: Record<string, unknown> }): Promise<{
    runId: string
    status: string
  }>
  resume(runId: string): Promise<{ runId: string; status: string; readySections: string[] }>
  pause(runId: string): Promise<{ runId: string; status: string }>
  cancel(runId: string): Promise<{ runId: string; status: string }>
  regenerateSection(runId: string, sectionKey: string): Promise<{ runId: string; readySections: string[] }>
  overrideSection(
    runId: string,
    sectionKey: string,
    content: string,
  ): Promise<{ runId: string; sectionKey: string; manualOverride: boolean }>
  export(runId: string, format: 'docx' | 'pdf'): Promise<{ runId: string; format: string; status: string; artifactId?: string }>
  getRun(runId: string): Promise<ReportRunDetail>
  getEvents(runId: string, afterSequence?: number): Promise<ReportEvent[]>
}

interface ApiReportEvent {
  id?: string
  report_run_id: string
  sequence: number
  event_type: string
  data_json: Record<string, unknown>
  created_at: string
}

const mapEvent = (item: ApiReportEvent): ReportEvent => ({
  id: item.id,
  runId: item.report_run_id,
  sequence: item.sequence,
  eventType: item.event_type,
  data: item.data_json,
  createdAt: item.created_at,
})

const unsupported = (): never => {
  throw new Error('报告执行需要 API 模式')
}

const apiProvider: ReportExecutionProvider = {
  plan: (request) => apiPost<ReportPlanResponse, ReportRunRequest>('/reports/plan', request),
  generate: (payload) => apiPost('/reports/generate', payload),
  resume: (runId) => apiPost(`/reports/runs/${runId}/resume`, {}),
  pause: (runId) => apiPost(`/reports/runs/${runId}/pause`, {}),
  cancel: (runId) => apiPost(`/reports/runs/${runId}/cancel`, {}),
  regenerateSection: (runId, sectionKey) => apiPost(`/reports/runs/${runId}/sections/${encodeURIComponent(sectionKey)}/regenerate`, {}),
  overrideSection: (runId, sectionKey, content) =>
    apiPost(`/reports/runs/${runId}/sections/${encodeURIComponent(sectionKey)}/override`, { content }),
  export: (runId, format) => apiPost(`/reports/runs/${runId}/export`, { format }),
  getRun: (runId) => apiGet(`/reports/runs/${runId}`),
  async getEvents(runId, afterSequence = 0) {
    const data = await apiGet<{ run_id: string; items: ApiReportEvent[] }>(`/reports/runs/${runId}/events`, {
      params: { after_sequence: afterSequence },
    })
    return data.items.map(mapEvent)
  },
}

const mockProvider: ReportExecutionProvider = {
  plan: unsupported,
  generate: unsupported,
  resume: unsupported,
  pause: unsupported,
  cancel: unsupported,
  regenerateSection: unsupported,
  overrideSection: unsupported,
  export: unsupported,
  getRun: unsupported,
  getEvents: unsupported,
}

/** Report planning and run control are selected once during bootstrap. */
export const reportExecutionProvider: ReportExecutionProvider = apiMode === 'api' ? apiProvider : mockProvider
