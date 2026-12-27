export interface ReportTemplate {
  id: string
  name: string
  type: string
  chapters: number
  updatedAt: string
  creator: string
  status: '已发布' | '草稿' | '已归档'
  color: string
  projectId?: string | null
}

export interface ReportTask {
  id: string
  name: string
  template: string
  status: '规划中' | '进行中' | '已暂停' | '等待依赖' | '等待用户' | '已完成' | '失败' | '已取消'
  progress: number
  createdAt: string
  project: string
  reportId?: string
  runId?: string
  artifactId?: string
  artifactRefs?: string[]
}

export interface ReportSectionState {
  sectionKey: string
  title: string
  status: '待处理' | '就绪' | '进行中' | '等待依赖' | '等待用户' | '已完成' | '失败' | '已跳过'
  progress: number
  attempt: number
  manualOverride: boolean
  sourceRefs: string[]
}

export interface ReportRunDetail extends ReportTask {
  reportVersion: number
  currentStage: string
  sections: ReportSectionState[]
  outputArtifacts: Array<{ id: string; type: string; format: string; status: string; url?: string }>
  error?: string | null
}

export interface ReportEvent {
  id?: string
  runId: string
  sequence: number
  eventType: string
  data: Record<string, unknown>
  createdAt: string
}
