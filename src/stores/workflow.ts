import { defineStore } from 'pinia'
import {
  archiveWorkflow,
  copyWorkflow,
  getWorkflowExecutions,
  getWorkflowNodeLibrary,
  getWorkflows,
  publishWorkflow,
  restoreWorkflow,
} from '@/services/workflow.service'
import type { Workflow, WorkflowExecution, WorkflowNodeData } from '@/types'
export const useWorkflowStore = defineStore('workflow', {
  state: () => ({
    workflows: [] as Workflow[],
    executions: [] as WorkflowExecution[],
    nodeLibrary: [] as WorkflowNodeData[],
    projectId: null as string | null,
    includeArchived: false,
    loaded: false,
    loading: false,
    error: '',
  }),
  actions: {
    async load(projectId?: string, includeArchived = false): Promise<void> {
      this.loading = true
      this.error = ''
      try {
        if (this.projectId !== projectId || this.includeArchived !== includeArchived) {
          this.workflows = []
          this.executions = []
        }
        this.projectId = projectId ?? null
        this.includeArchived = includeArchived
        this.workflows = await getWorkflows(projectId, includeArchived)
        this.executions = await getWorkflowExecutions(projectId)
        this.nodeLibrary = await getWorkflowNodeLibrary()
        this.loaded = true
      } catch (error) {
        this.error = error instanceof Error ? error.message : '工作流数据加载失败'
        this.loaded = false
        throw error
      } finally {
        this.loading = false
      }
    },
    async archive(workflowId: string): Promise<void> {
      await archiveWorkflow(workflowId)
      this.workflows = this.workflows.filter((item) => item.id !== workflowId)
    },
    async copy(workflowId: string): Promise<void> {
      await copyWorkflow(workflowId)
      await this.load(this.projectId ?? undefined, this.includeArchived)
    },
    async publish(workflowId: string): Promise<void> {
      await publishWorkflow(workflowId)
      await this.load(this.projectId ?? undefined, this.includeArchived)
    },
    async restore(workflowId: string): Promise<void> {
      await restoreWorkflow(workflowId)
      await this.load(this.projectId ?? undefined, this.includeArchived)
    },
  },
})
