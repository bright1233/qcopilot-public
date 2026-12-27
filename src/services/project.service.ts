import { mockProjects } from '@/mock/projects'
import { apiGet, apiPatch, apiPost, isApiMode } from '@/api/client'
import type { Project } from '@/types'

interface ApiProject {
  id: string
  name: string
  type?: string
  description: string
  status: string
  updated_at: string
  member_count?: number
  color?: string
  bbox?: [number, number, number, number] | null
}
interface ProjectPage {
  items: ApiProject[]
  total: number
  page: number
  page_size: number
}

export interface ProjectListQuery {
  keyword?: string
  type?: string
  status?: string
  page?: number
  pageSize?: number
}

export interface ProjectPageResult {
  items: Project[]
  total: number
  page: number
  pageSize: number
}

const statusMap: Record<string, Project['status']> = { active: '进行中', completed: '已完成', draft: '草稿', archived: '已归档' }
const mapProject = (project: ApiProject): Project => ({
  id: project.id,
  name: project.name,
  type: project.type ?? '找矿预测',
  description: project.description,
  status: statusMap[project.status] ?? '进行中',
  updatedAt: project.updated_at.replace('T', ' ').slice(0, 16),
  memberCount: project.member_count ?? 0,
  color: project.color ?? '#2f80ed',
  bbox: project.bbox ?? undefined,
})

export async function getProjectPage(query: ProjectListQuery = {}): Promise<ProjectPageResult> {
  if (isApiMode()) {
    const page = await apiGet<ProjectPage>('/projects', {
      params: {
        keyword: query.keyword?.trim() || undefined,
        type: query.type || undefined,
        status: query.status || undefined,
        page: query.page ?? 1,
        page_size: query.pageSize ?? 20,
      },
    })
    return { items: page.items.map(mapProject), total: page.total, page: page.page, pageSize: page.page_size }
  }
  const keyword = query.keyword?.trim().toLowerCase() ?? ''
  const items = mockProjects.filter((project) => {
    const matchesKeyword = !keyword || `${project.name} ${project.description}`.toLowerCase().includes(keyword)
    const matchesType = !query.type || project.type === query.type
    const matchesStatus = !query.status || project.status === query.status
    return matchesKeyword && matchesType && matchesStatus
  })
  const page = query.page ?? 1
  const pageSize = query.pageSize ?? 20
  return { items: items.slice((page - 1) * pageSize, page * pageSize), total: items.length, page, pageSize }
}

export async function getProjects(): Promise<Project[]> {
  const page = await getProjectPage({ page: 1, pageSize: 100 })
  return page.items
}

export async function getProjectById(id: string): Promise<Project | undefined> {
  if (isApiMode()) {
    const project = await apiGet<ApiProject>(`/projects/${id}`)
    return mapProject(project)
  }
  return mockProjects.find((project) => project.id === id)
}

export interface ProjectInput {
  name: string
  description: string
  type: string
  color: string
}
export async function createProject(input: ProjectInput): Promise<Project> {
  if (!isApiMode()) return { ...input, id: `project-${Date.now()}`, status: '草稿', updatedAt: '刚刚', memberCount: 0 }
  return mapProject(await apiPost<ApiProject, ProjectInput>('/projects', input))
}

export async function updateProject(id: string, input: Partial<ProjectInput>): Promise<Project> {
  if (!isApiMode()) return { ...(mockProjects.find((project) => project.id === id) as Project), ...input, updatedAt: '刚刚' }
  return mapProject(await apiPatch<ApiProject, Partial<ProjectInput>>(`/projects/${id}`, input))
}

export async function archiveProject(id: string): Promise<void> {
  if (isApiMode()) await apiPost(`/projects/${id}/archive`, {})
}
