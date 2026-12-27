import { defineStore } from 'pinia'
import {
  archiveReportTemplate,
  cancelReport,
  copyReportTemplate,
  createReportTemplate,
  generateReport,
  getReportEvents,
  getReportExports,
  getReportRun,
  getReportTemplateDetail,
  getReportTasks,
  getReportTemplates,
  overrideReportSection,
  pauseReport,
  planReport,
  regenerateReportSection,
  resumeReport,
  updateReportTemplate,
} from '@/services/report.service'
import type { ReportExportRecord, ReportTemplateDetail } from '@/services/report.service'
import type { ReportEvent, ReportRunDetail, ReportTask, ReportTemplate } from '@/types'
export const useReportStore = defineStore('report', {
  state: () => ({
    templates: [] as ReportTemplate[],
    tasks: [] as ReportTask[],
    exports: [] as ReportExportRecord[],
    exportTotal: 0,
    selectedRun: null as ReportRunDetail | null,
    events: [] as ReportEvent[],
    loaded: false,
    loading: false,
    error: '',
    projectId: null as string | null,
  }),
  actions: {
    async load(projectId?: string): Promise<void> {
      this.loading = true
      this.error = ''
      try {
        if (this.projectId !== projectId) {
          this.tasks = []
          this.exports = []
          this.selectedRun = null
          this.events = []
        }
        this.projectId = projectId ?? null
        const [templates, tasks, exports] = await Promise.all([
          getReportTemplates(projectId),
          getReportTasks(projectId),
          getReportExports(projectId),
        ])
        this.templates = templates
        this.tasks = tasks
        this.exports = exports.items
        this.exportTotal = exports.total
        this.loaded = true
      } catch (error) {
        this.error = error instanceof Error ? error.message : '报告数据加载失败'
      } finally {
        this.loading = false
      }
    },
    async loadRun(runId: string): Promise<void> {
      this.selectedRun = await getReportRun(runId)
      this.events = await getReportEvents(runId)
    },
    async loadTemplate(templateId: string): Promise<ReportTemplateDetail> {
      return getReportTemplateDetail(templateId)
    },
    async createTemplate(payload: Parameters<typeof createReportTemplate>[0]): Promise<ReportTemplateDetail> {
      const result = await createReportTemplate(payload)
      this.loaded = false
      await this.load(this.projectId ?? undefined)
      return result
    },
    async updateTemplate(templateId: string, payload: Parameters<typeof updateReportTemplate>[1]): Promise<ReportTemplateDetail> {
      const result = await updateReportTemplate(templateId, payload)
      this.loaded = false
      await this.load(this.projectId ?? undefined)
      return result
    },
    async copyTemplate(templateId: string): Promise<ReportTemplateDetail> {
      const result = await copyReportTemplate(templateId)
      this.loaded = false
      await this.load(this.projectId ?? undefined)
      return result
    },
    async archiveTemplate(templateId: string): Promise<{ id: string; status: string }> {
      const result = await archiveReportTemplate(templateId)
      this.loaded = false
      await this.load(this.projectId ?? undefined)
      return result
    },
    async createPlan(request: Parameters<typeof planReport>[0]): Promise<Awaited<ReturnType<typeof planReport>>> {
      return planReport(request)
    },
    async startGeneration(payload: Parameters<typeof generateReport>[0]): Promise<Awaited<ReturnType<typeof generateReport>>> {
      return generateReport(payload)
    },
    async resume(runId: string): Promise<Awaited<ReturnType<typeof resumeReport>>> {
      return resumeReport(runId)
    },
    async pause(runId: string): Promise<Awaited<ReturnType<typeof pauseReport>>> {
      return pauseReport(runId)
    },
    async cancel(runId: string): Promise<Awaited<ReturnType<typeof cancelReport>>> {
      return cancelReport(runId)
    },
    async regenerateSection(runId: string, sectionKey: string): Promise<Awaited<ReturnType<typeof regenerateReportSection>>> {
      return regenerateReportSection(runId, sectionKey)
    },
    async overrideSection(runId: string, sectionKey: string, content: string): Promise<Awaited<ReturnType<typeof overrideReportSection>>> {
      return overrideReportSection(runId, sectionKey, content)
    },
  },
})
