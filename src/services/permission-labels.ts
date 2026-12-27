const ROLE_LABELS: Record<string, string> = {
  admin: '系统管理员',
  administrator: '系统管理员',
  role_admin: '系统管理员',
  系统管理员: '系统管理员',
  user: '普通用户',
  role_user: '普通用户',
  viewer: '只读用户',
  普通用户: '普通用户',
}

const PERMISSION_LABELS: Record<string, string> = {
  '*': '全部系统权限',
  'projects.read.all': '查看项目',
  'projects.write.all': '管理项目',
  'data.read': '查看数据',
  'data.write': '管理数据',
  'layers.read': '查看图层',
  'layers.write': '编辑图层',
  'knowledge.read': '查看知识库',
  'knowledge.write': '管理知识库',
  'workflow.read': '查看工作流',
  'workflow.write': '管理工作流',
  'report.read': '查看报告',
  'report.write': '管理报告',
  'copilot.use': '使用 QCopilot 助手',
  'mcp.resource.read': '查看 MCP 资源',
  'mcp.tool.execute': '执行 MCP 工具',
  'users.manage': '管理用户',
  'roles.manage': '管理角色',
}

export const formatRoleLabel = (role?: string | null): string => {
  if (!role) return '当前用户'
  return ROLE_LABELS[role] ?? role
}

export const formatPermissionLabel = (permission: string): string => PERMISSION_LABELS[permission] ?? permission

export const formatPermissionLabels = (permissions?: string[] | null): string[] => {
  const values = permissions ?? []
  if (!values.length) return ['服务端已授权']
  return values.map(formatPermissionLabel)
}
