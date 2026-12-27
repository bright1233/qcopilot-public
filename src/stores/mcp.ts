import { defineStore } from 'pinia'
import {
  getMcpCallRecords,
  getMcpPermissions,
  getMcpResources,
  getMcpServers,
  setMcpResourceEnabled,
  setMcpToolEnabled,
  syncMcpServer,
  testMcpServer,
  updateMcpPermission,
  updateMcpToolPolicy,
} from '@/services/mcp.service'
import type { McpCallRecord, McpPermission, McpResource, McpServer } from '@/types'
export const useMcpStore = defineStore('mcp', {
  state: () => ({
    servers: [] as McpServer[],
    permissions: [] as McpPermission[],
    calls: [] as McpCallRecord[],
    resources: [] as McpResource[],
    selectedId: '',
    loaded: false,
    projectId: null as string | null,
  }),
  getters: { selected: (state): McpServer | undefined => state.servers.find((server) => server.id === state.selectedId) },
  actions: {
    async load(projectId?: string): Promise<void> {
      if (this.projectId !== projectId) {
        this.servers = []
        this.permissions = []
        this.calls = []
        this.resources = []
        this.selectedId = ''
        this.loaded = false
      }
      this.projectId = projectId ?? null
      this.servers = await getMcpServers(projectId)
      this.permissions = await getMcpPermissions(projectId)
      this.calls = await getMcpCallRecords(projectId)
      this.selectedId = this.servers[0]?.id ?? ''
      await this.loadResources()
      this.loaded = true
    },
    async refresh(projectId?: string): Promise<void> {
      this.loaded = false
      await this.load(projectId)
    },
    async loadResources(): Promise<void> {
      this.resources = this.selectedId ? await getMcpResources(this.selectedId) : []
    },
    addServer(server: McpServer): void {
      this.servers.push(server)
      this.selectedId = server.id
      this.resources = []
    },
    async toggleTool(serverId: string, toolId: string, enabled: boolean): Promise<void> {
      const server = this.servers.find((item) => item.id === serverId)
      const tool = server?.toolsList.find((item) => item.id === toolId)
      if (tool) {
        const previous = tool.enabled
        try {
          await setMcpToolEnabled(tool, enabled)
          tool.enabled = enabled
        } catch (error) {
          tool.enabled = previous
          throw error
        }
      }
    },
    async updateToolPolicy(serverId: string, toolId: string, changes: Parameters<typeof updateMcpToolPolicy>[1]): Promise<void> {
      const server = this.servers.find((item) => item.id === serverId)
      const tool = server?.toolsList.find((item) => item.id === toolId)
      if (!tool) throw new Error('MCP 工具不存在')
      await updateMcpToolPolicy(tool, changes)
      Object.assign(tool, {
        risk: changes.risk_level === 'high' ? '高' : changes.risk_level === 'medium' ? '中' : '低',
        sideEffect: changes.side_effect,
        idempotent: changes.idempotent,
        requiresConfirmation: changes.requires_confirmation,
        workflowCompatible: changes.workflow_compatible,
      })
    },
    async toggleResource(resourceId: string, enabled: boolean): Promise<void> {
      const resource = this.resources.find((item) => item.id === resourceId)
      if (resource) {
        const previous = resource.enabled
        try {
          await setMcpResourceEnabled(resource, enabled)
          resource.enabled = enabled
        } catch (error) {
          resource.enabled = previous
          throw error
        }
      }
    },
    async togglePermission(id: string, enabled: boolean): Promise<void> {
      const permission = this.permissions.find((item) => item.id === id)
      if (!permission) return
      const previous = permission.enabled
      try {
        const saved = await updateMcpPermission(id, enabled)
        Object.assign(permission, saved)
      } catch (error) {
        permission.enabled = previous
        throw error
      }
    },
    async testSelected(): Promise<{ status: string; message?: string }> {
      return this.selectedId ? testMcpServer(this.selectedId) : { status: 'unknown', message: '未选择 MCP Server' }
    },
    async syncSelected(): Promise<void> {
      if (this.selectedId) {
        await syncMcpServer(this.selectedId)
        await this.refresh(this.projectId ?? undefined)
      }
    },
  },
})
