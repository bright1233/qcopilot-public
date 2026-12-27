import { mockReportTasks } from '@/mock/reports'
import { apiDelete, apiGet, apiPatch, apiPost, isApiMode } from '@/api/client'
import { mapReport, reportCatalogProvider, type ApiReport } from '@/bootstrap/report-catalog'
import { reportExecutionProvider } from '@/bootstrap/report-execution'
import { reportTransportProvider, type ReportEventStream } from '@/bootstrap/report-transport'
import type { ReportEvent, ReportRunDetail, ReportTask, ReportTemplate } from '@/types'
export interface ReportTemplateDefinitionPayload {
  template_id: string
  version: number
  report_type: string
  section_schema: Array<Record<string, unknown>>
  [key: string]: unknown
}
export interface ReportTemplateDetail {
  template: {
    id: string
    projectId?: string | null
    organizationId?: string | null
    name: string
    reportType: string
    description: string
    scopeType: string
    currentVersion: number
    status: string
    createdBy: string
    createdAt: string
    updatedAt: string
  }
  version: {
    id: string
    templateId: string
    version: number
    definition: ReportTemplateDefinitionPayload
    styleSnapshot: Record<string, unknown>
    createdBy: string
    createdAt: string
    published: boolean
  }
}
export interface ReportExportRecord {
  id: string
  artifactId: string
  artifactType: string
  format: string
  name: string
  reportId: string
  runId: string
  projectId: string
  status: string
  size: string
  createdAt: string
}
interface ReportRunRequest {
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
interface ReportPlanResponse {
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
const formatBytes = (value: number | null | undefined): string => {
  if (value === null || value === undefined) return '—'
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / (1024 * 1024)).toFixed(1)} MB`
}
const mapExport = (item: {
  id: string
  artifact_id: string
  artifact_type: string
  format: string
  name: string
  report_id: string
  run_id: string
  project_id: string
  status: string
  size_bytes?: number | null
  created_at: string
}): ReportExportRecord => ({
  id: item.id,
  artifactId: item.artifact_id,
  artifactType: item.artifact_type,
  format: item.format,
  name: item.name,
  reportId: item.report_id,
  runId: item.run_id,
  projectId: item.project_id,
  status: item.status,
  size: formatBytes(item.size_bytes),
  createdAt: item.created_at.replace('T', ' ').slice(0, 19),
})
export async function getReportTemplates(projectId?: string): Promise<ReportTemplate[]> {
  return reportCatalogProvider.templates(projectId)
}
export async function getReportTemplateDetail(templateId: string): Promise<ReportTemplateDetail> {
  if (!isApiMode()) throw new Error('报告模板详情需要 API 模式')
  return apiGet<ReportTemplateDetail>(`/reports/templates/${encodeURIComponent(templateId)}`)
}
export async function createReportTemplate(payload: {
  name: string
  reportType: string
  description?: string
  projectId?: string
  scopeType?: string
  definition?: ReportTemplateDefinitionPayload
  styleSnapshot?: Record<string, unknown>
}): Promise<ReportTemplateDetail> {
  if (!isApiMode()) throw new Error('报告模板保存需要 API 模式')
  return apiPost<ReportTemplateDetail, typeof payload>('/reports/templates', payload)
}
export async function updateReportTemplate(
  templateId: string,
  payload: {
    name?: string
    description?: string
    projectId?: string | null
    scopeType?: string
    status?: string
    definition?: ReportTemplateDefinitionPayload
    styleSnapshot?: Record<string, unknown>
  },
): Promise<ReportTemplateDetail> {
  if (!isApiMode()) throw new Error('报告模板保存需要 API 模式')
  return apiPatch<ReportTemplateDetail, typeof payload>(`/reports/templates/${encodeURIComponent(templateId)}`, payload)
}
export async function copyReportTemplate(templateId: string): Promise<ReportTemplateDetail> {
  if (!isApiMode()) throw new Error('报告模板复制需要 API 模式')
  return apiPost<ReportTemplateDetail, Record<string, never>>(`/reports/templates/${encodeURIComponent(templateId)}/copy`, {})
}
export async function archiveReportTemplate(templateId: string): Promise<{ id: string; status: string }> {
  if (!isApiMode()) throw new Error('报告模板归档需要 API 模式')
  return apiDelete<{ id: string; status: string }>(`/reports/templates/${encodeURIComponent(templateId)}`)
}
export async function getReportTasks(projectId?: string): Promise<ReportTask[]> {
  return reportCatalogProvider.tasks(projectId)
}
export async function getReport(reportId: string): Promise<ReportTask> {
  if (!isApiMode()) {
    const item = mockReportTasks.find((task) => task.reportId === reportId || task.id === reportId)
    if (!item) throw new Error('报告不存在')
    return item
  }
  const item = await apiGet<ApiReport>(`/reports/${encodeURIComponent(reportId)}`)
  return mapReport(item)
}
export async function getReportExports(projectId?: string): Promise<{ items: ReportExportRecord[]; total: number }> {
  if (!isApiMode()) return { items: [], total: 0 }
  const page = await apiGet<{
    items: Array<{
      id: string
      artifact_id: string
      artifact_type: string
      format: string
      name: string
      report_id: string
      run_id: string
      project_id: string
      status: string
      size_bytes?: number | null
      created_at: string
    }>
    total: number
  }>('/reports/exports', { params: projectId ? { project_id: projectId } : undefined })
  return { items: page.items.map(mapExport), total: page.total }
}
export async function planReport(request: ReportRunRequest): Promise<ReportPlanResponse> {
  return reportExecutionProvider.plan(request)
}
export async function generateReport(payload: {
  planId: string
  projectId: string
  reportId?: string
  packages?: Record<string, unknown>
}): Promise<{ runId: string; status: string }> {
  return reportExecutionProvider.generate(payload)
}
export async function resumeReport(runId: string): Promise<{ runId: string; status: string; readySections: string[] }> {
  return reportExecutionProvider.resume(runId)
}
export async function pauseReport(runId: string): Promise<{ runId: string; status: string }> {
  return reportExecutionProvider.pause(runId)
}
export async function cancelReport(runId: string): Promise<{ runId: string; status: string }> {
  return reportExecutionProvider.cancel(runId)
}
export async function regenerateReportSection(runId: string, sectionKey: string): Promise<{ runId: string; readySections: string[] }> {
  return reportExecutionProvider.regenerateSection(runId, sectionKey)
}
export async function overrideReportSection(
  runId: string,
  sectionKey: string,
  content: string,
): Promise<{ runId: string; sectionKey: string; manualOverride: boolean }> {
  return reportExecutionProvider.overrideSection(runId, sectionKey, content)
}
export async function exportReport(
  runId: string,
  format: 'docx' | 'pdf',
): Promise<{ runId: string; format: string; status: string; artifactId?: string }> {
  return reportExecutionProvider.export(runId, format)
}
export async function downloadReportArtifact(runId: string, artifactId: string): Promise<string> {
  return reportTransportProvider.downloadArtifact(runId, artifactId)
}
export async function getReportRun(runId: string): Promise<ReportRunDetail> {
  return reportExecutionProvider.getRun(runId)
}
export async function getReportEvents(runId: string, afterSequence = 0): Promise<ReportEvent[]> {
  return reportExecutionProvider.getEvents(runId, afterSequence)
}
export type { ReportEventStream } from '@/bootstrap/report-transport'
export function openReportEventStream(
  runId: string,
  afterSequence = 0,
  onEvent: (event: ReportEvent) => void,
  onError?: (error: Error) => void,
): ReportEventStream {
  return reportTransportProvider.openEventStream(runId, afterSequence, onEvent, onError)
}
