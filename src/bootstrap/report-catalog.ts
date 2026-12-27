import { apiGet, apiMode } from '@/api/client'
import { mockReportTasks, mockReportTemplates } from '@/mock/reports'
import type { ReportTask, ReportTemplate } from '@/types'

export interface ApiReport {
  id: string
  report_id?: string | null
  run_id?: string | null
  artifact_id?: string | null
  artifact_refs?: Array<{ artifact_id?: string; status?: string; format?: string }>
  name: string
  template: string
  status: ReportTask['status']
  progress: number
  created_at: string
  project: string
}

interface ReportPage {
  items: ApiReport[]
}

interface ApiTemplate {
  id: string
  name: string
  type: string
  chapters: number
  updated_at: string
  creator: string
  status: ReportTemplate['status']
  color: string
  project_id?: string | null
}

interface TemplatePage {
  items: ApiTemplate[]
}

export const mapReport = (item: ApiReport): ReportTask => ({
  // Keep the legacy task key as the run id for controls, while exposing the
  // three durable identities separately to callers and the detail route.
  id: item.run_id ?? item.id,
  reportId: item.report_id ?? item.id,
  runId: item.run_id ?? undefined,
  artifactId: item.artifact_id ?? undefined,
  artifactRefs: (item.artifact_refs ?? []).map((ref) => String(ref.artifact_id ?? '')).filter(Boolean),
  name: item.name,
  template: item.template,
  status: item.status,
  progress: item.progress,
  createdAt: item.created_at.replace('T', ' ').slice(0, 19),
  project: item.project,
})

const mapTemplate = (item: ApiTemplate): ReportTemplate => ({
  id: item.id,
  name: item.name,
  type: item.type,
  chapters: item.chapters,
  updatedAt: item.updated_at.replace('T', ' ').slice(0, 10),
  creator: item.creator,
  status: item.status,
  color: item.color,
  projectId: item.project_id ?? null,
})

export interface ReportCatalogProvider {
  templates(projectId?: string): Promise<ReportTemplate[]>
  tasks(projectId?: string): Promise<ReportTask[]>
}

const mockProvider: ReportCatalogProvider = {
  async templates() {
    return [...mockReportTemplates]
  },
  async tasks(projectId) {
    return projectId ? mockReportTasks.filter((item) => item.project === projectId) : [...mockReportTasks]
  },
}

const apiProvider: ReportCatalogProvider = {
  async templates(projectId) {
    const page = await apiGet<TemplatePage>('/reports/templates', {
      params: projectId ? { project_id: projectId } : undefined,
    })
    return page.items.map(mapTemplate)
  },
  async tasks(projectId) {
    const page = await apiGet<ReportPage>('/reports', { params: projectId ? { project_id: projectId } : undefined })
    return page.items.map(mapReport)
  },
}

/** Report catalog transport is selected once during bootstrap. */
export const reportCatalogProvider: ReportCatalogProvider = apiMode === 'api' ? apiProvider : mockProvider
