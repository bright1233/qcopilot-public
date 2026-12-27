import { mockMcpCalls, mockMcpPermissions, mockMcpServers } from '@/mock/mcp'
import { apiDelete, apiGet, apiPatch, apiPost, isApiMode } from '@/api/client'
import type { McpCallRecord, McpPermission, McpResource, McpServer } from '@/types'
interface ApiTool {
  id: string
  server_id: string
  remote_name: string
  display_name: string
  description: string
  enabled: boolean
  risk_level: string
  side_effect: string
  idempotent: boolean
  requires_confirmation: boolean
  workflow_compatible: boolean
  review_status: string
  schema_fingerprint: string
}
interface ApiServer {
  id: string
  server_key: string
  name: string
  transport: string
  endpoint: string | null
  auth_type: string
  status: string
  enabled: boolean
  updated_at: string
  description: string
}
interface ApiResource {
  id: string
  uri: string
  name: string
  description: string
  mime_type?: string
  enabled: boolean
  fingerprint?: string
}
interface ApiPermission {
  id: string
  server_id?: string | null
  mcp_tool_id?: string | null
  server_name?: string | null
  tool_name?: string | null
  subject_type: string
  subject_id: string
  scope_type: string
  actions: string[]
  enabled: boolean
  risk_level?: string | null
  review_status?: string | null
  schema_fingerprint?: string | null
  expires_at?: string | null
}
interface ServerPage {
  items: ApiServer[]
  total: number
  page: number
  page_size: number
}
const riskLabel = (value: string): McpServer['toolsList'][number]['risk'] =>
  value === 'high' || value === 'critical' ? '高' : value === 'medium' ? '中' : '低'
const typeLabel = (value: string): McpServer['toolsList'][number]['type'] =>
  value === 'write' || value === 'external' ? '写入' : value === 'read' || value === 'readonly' ? '查询' : '分析'
const mapTool = (item: ApiTool): McpServer['toolsList'][number] => ({
  id: item.id,
  name: item.remote_name || item.display_name,
  description: item.description,
  type: typeLabel(item.side_effect),
  enabled: item.enabled && item.review_status === 'approved',
  risk: riskLabel(item.risk_level),
  serverId: item.server_id,
  sideEffect: item.side_effect,
  idempotent: item.idempotent,
  requiresConfirmation: item.requires_confirmation,
  workflowCompatible: item.workflow_compatible,
  reviewStatus: item.review_status,
  schemaFingerprint: item.schema_fingerprint,
})
const mapResource = (item: ApiResource, serverId: string): McpResource => ({
  id: item.id,
  uri: item.uri,
  name: item.name,
  description: item.description,
  mimeType: item.mime_type,
  enabled: item.enabled,
  fingerprint: item.fingerprint,
  serverId,
})
const mapServer = (item: ApiServer, toolsList: McpServer['toolsList'], resources: number): McpServer => ({
  id: item.id,
  name: item.name,
  icon: item.name.slice(0, 1).toUpperCase(),
  connectionType: item.transport,
  address: item.endpoint ?? `stdio://${item.id}`,
  status: item.status === 'healthy' ? '在线' : '离线',
  tools: toolsList.length,
  resources,
  updatedAt: item.updated_at?.replace('T', ' ').slice(0, 19) ?? '-',
  description: item.description,
  toolsList,
  transport: item.transport,
  authType: item.auth_type,
  enabled: item.enabled,
})
export async function getMcpServers(projectId?: string): Promise<McpServer[]> {
  if (isApiMode()) {
    const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
    const page = await apiGet<ServerPage>(`/mcp/servers${query}`)
    return Promise.all(
      page.items.map(async (item) => {
        const tools = await apiGet<{ items: ApiTool[] }>(`/mcp/servers/${item.id}/tools`)
        const resources = await apiGet<{ items: unknown[] }>(`/mcp/servers/${item.id}/resources`)
        return mapServer(item, tools.items.map(mapTool), resources.items.length)
      }),
    )
  }
  return [...mockMcpServers]
}
export async function getMcpResources(serverId: string): Promise<McpResource[]> {
  if (!isApiMode()) return []
  const response = await apiGet<{ items: ApiResource[] }>(`/mcp/servers/${serverId}/resources`)
  return response.items.map((item) => mapResource(item, serverId))
}
const permissionSubjectType = (value: string): McpPermission['subjectType'] => (value === 'user' || value === '用户' ? '用户' : '角色')
const permissionScopeLabel = (item: ApiPermission): string =>
  item.tool_name ? `${item.server_name ?? 'MCP Server'} / ${item.tool_name}` : (item.server_name ?? `${item.scope_type} MCP 权限`)
const mapPermission = (item: ApiPermission): McpPermission => ({
  id: item.id,
  subject: item.subject_id,
  subjectType: permissionSubjectType(item.subject_type),
  scope: permissionScopeLabel(item),
  actions: item.actions ?? [],
  enabled: item.enabled,
  serverId: item.server_id ?? undefined,
  toolId: item.mcp_tool_id ?? undefined,
  serverName: item.server_name ?? undefined,
  toolName: item.tool_name ?? undefined,
  riskLevel: item.risk_level ?? undefined,
  reviewStatus: item.review_status ?? undefined,
  schemaFingerprint: item.schema_fingerprint ?? undefined,
  expiresAt: item.expires_at ?? null,
})
export async function getMcpPermissions(projectId?: string): Promise<McpPermission[]> {
  if (!isApiMode()) return mockMcpPermissions
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
  const response = await apiGet<{ items: ApiPermission[] }>(`/mcp/permissions${query}`)
  return response.items.map(mapPermission)
}
export async function updateMcpPermission(permissionId: string, enabled: boolean): Promise<McpPermission> {
  if (!isApiMode()) throw new Error('MCP 权限修改需要 API 模式')
  const item = await apiPatch<ApiPermission, { enabled: boolean }>(`/mcp/permissions/${permissionId}`, { enabled })
  return mapPermission(item)
}
export async function getMcpCallRecords(projectId?: string): Promise<McpCallRecord[]> {
  if (!isApiMode()) return mockMcpCalls
  const data = await apiGet<{
    items: Array<{ id: string; tool_id?: string; event_type: string; created_at: string; data: Record<string, unknown> }>
  }>(`/mcp/audit${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''}`)
  return data.items.map((item) => ({
    id: item.id,
    tool: item.tool_id ?? item.event_type,
    caller: String(item.data.actor_id ?? '-'),
    status: item.event_type.includes('failed') ? '失败' : '成功',
    calledAt: item.created_at.replace('T', ' ').slice(0, 19),
    duration: '-',
  }))
}
export async function setMcpToolEnabled(tool: McpServer['toolsList'][number], enabled: boolean): Promise<void> {
  if (!isApiMode()) return
  if (!enabled) {
    await apiPost(`/mcp/tools/${tool.id}/disable`, {})
    return
  }
  await apiPost(`/mcp/tools/${tool.id}/approve`, {
    risk_level: tool.risk === '高' ? 'high' : tool.risk === '中' ? 'medium' : 'low',
    side_effect: tool.sideEffect ?? 'read',
    idempotent: tool.idempotent ?? true,
    requires_confirmation: tool.requiresConfirmation ?? tool.risk === '高',
    workflow_compatible: tool.workflowCompatible ?? false,
  })
}
export async function updateMcpToolPolicy(
  tool: McpServer['toolsList'][number],
  changes: {
    risk_level?: string
    side_effect?: string
    idempotent?: boolean
    requires_confirmation?: boolean
    workflow_compatible?: boolean
  },
): Promise<void> {
  if (!isApiMode()) throw new Error('MCP 工具策略修改需要 API 模式')
  await apiPatch(`/mcp/tools/${tool.id}/policy`, changes)
}
export async function setMcpResourceEnabled(resource: McpResource, enabled: boolean): Promise<void> {
  if (!isApiMode()) return
  await apiPost(`/mcp/resources/${resource.id}/${enabled ? 'enable' : 'disable'}`, {})
}
export async function testMcpServer(serverId: string): Promise<{ status: string; message?: string }> {
  if (!isApiMode()) return { status: 'unknown', message: 'Mock 模式未执行连接测试' }
  return apiPost(`/mcp/servers/${serverId}/test`, {})
}
export async function syncMcpServer(serverId: string): Promise<Record<string, unknown>> {
  if (!isApiMode()) return {}
  return apiPost(`/mcp/servers/${serverId}/sync`, {})
}
export async function disableMcpServer(serverId: string): Promise<void> {
  if (!isApiMode()) throw new Error('MCP Server 管理需要 API 模式')
  await apiDelete(`/mcp/servers/${serverId}`)
}
export async function createMcpServer(input: {
  name: string
  connectionType: string
  address: string
  description: string
}): Promise<McpServer> {
  if (!isApiMode()) {
    return {
      id: `mcp-${Date.now()}`,
      name: input.name,
      icon: input.name.slice(0, 1).toUpperCase(),
      connectionType: input.connectionType,
      address: input.address,
      status: '离线',
      tools: 0,
      resources: 0,
      updatedAt: '刚刚',
      description: input.description,
      toolsList: [],
    }
  }
  const serverKey = `${
    input.name
      .toLowerCase()
      .replace(/[^a-z0-9]+/gu, '_')
      .replace(/^_|_$/gu, '') || 'mcp_server'
  }_${Date.now()}`.slice(0, 120)
  const transport = input.connectionType === 'stdio' ? 'stdio' : 'streamable_http'
  const item = await apiPost<ApiServer, Record<string, unknown>>('/mcp/servers', {
    server_key: serverKey,
    name: input.name,
    description: input.description,
    transport,
    endpoint: transport === 'streamable_http' ? input.address : undefined,
  })
  return mapServer(item, [], 0)
}

export async function updateMcpServer(
  serverId: string,
  input: { name?: string; description?: string; address?: string },
): Promise<McpServer> {
  if (!isApiMode()) throw new Error('MCP Server 编辑需要 API 模式')
  const item = await apiPatch<ApiServer, Record<string, unknown>>(`/mcp/servers/${encodeURIComponent(serverId)}`, {
    name: input.name,
    description: input.description,
    ...(input.address ? { endpoint: input.address } : {}),
  })
  const tools = await apiGet<{ items: ApiTool[] }>(`/mcp/servers/${encodeURIComponent(serverId)}/tools`)
  const resources = await apiGet<{ items: unknown[] }>(`/mcp/servers/${encodeURIComponent(serverId)}/resources`)
  return mapServer(item, tools.items.map(mapTool), resources.items.length)
}
