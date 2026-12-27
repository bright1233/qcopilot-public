export interface McpTool {
  id: string
  name: string
  description: string
  type: '查询' | '分析' | '写入'
  enabled: boolean
  risk: '低' | '中' | '高'
  serverId?: string
  sideEffect?: string
  idempotent?: boolean
  requiresConfirmation?: boolean
  workflowCompatible?: boolean
  reviewStatus?: string
  schemaFingerprint?: string
}

export interface McpServer {
  id: string
  name: string
  icon: string
  connectionType: string
  address: string
  status: '在线' | '离线'
  tools: number
  resources: number
  updatedAt: string
  description: string
  toolsList: McpTool[]
  transport?: string
  authType?: string
  enabled?: boolean
}

export interface McpResource {
  id: string
  uri: string
  name: string
  description: string
  mimeType?: string
  enabled: boolean
  fingerprint?: string
  serverId: string
}

export interface McpPermission {
  id: string
  subject: string
  subjectType: '用户' | '角色'
  scope: string
  actions: string[]
  enabled: boolean
  serverId?: string
  toolId?: string
  serverName?: string
  toolName?: string
  riskLevel?: string
  reviewStatus?: string
  schemaFingerprint?: string
  expiresAt?: string | null
}

export interface McpCallRecord {
  id: string
  tool: string
  caller: string
  status: '成功' | '失败' | '运行中'
  calledAt: string
  duration: string
}
