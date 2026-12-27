import { defineStore } from 'pinia'
import { getProjectById, getProjects } from '@/services/project.service'
import { getActiveProjectId, setActiveProjectId } from '@/services/project-context'
import type { Project } from '@/types'

export const useProjectStore = defineStore('project', {
  state: () => ({
    projects: [] as Project[],
    currentProject: null as Project | null,
    loaded: false,
    error: '',
  }),
  actions: {
    async loadProjects(): Promise<void> {
      this.error = ''
      try {
        this.projects = await getProjects()
        const activeId = getActiveProjectId()
        this.currentProject = this.projects.find((project) => project.id === activeId) ?? this.projects[0] ?? null
        if (this.currentProject) setActiveProjectId(this.currentProject.id)
        this.loaded = true
      } catch (error: unknown) {
        this.error = error instanceof Error ? error.message : '项目加载失败'
        this.loaded = false
        throw error
      }
    },
    async setCurrentProject(id: string): Promise<void> {
      this.currentProject = (await getProjectById(id)) ?? null
      if (this.currentProject) setActiveProjectId(this.currentProject.id)
    },
  },
})
