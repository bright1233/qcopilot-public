export interface MockUser {
  id: string
  name: string
  email: string
  role: string
  status: '启用' | '停用'
  lastLogin: string
}
export interface MockRole {
  id: string
  name: string
  description: string
  users: number
  permissions: string[]
}
export const mockUsers: MockUser[] = [
  { id: 'user-001', name: 'admin', email: 'admin@qcopilot.local', role: '系统管理员', status: '启用', lastLogin: '2026-08-13 10:28' },
  { id: 'user-002', name: 'zhangwei', email: 'zhangwei@qcopilot.local', role: '地质分析师', status: '启用', lastLogin: '2026-08-13 09:15' },
  { id: 'user-003', name: 'liuyang', email: 'liuyang@qcopilot.local', role: '数据工程师', status: '启用', lastLogin: '2026-08-12 16:42' },
  { id: 'user-004', name: 'wangjun', email: 'wangjun@qcopilot.local', role: '普通用户', status: '停用', lastLogin: '2026-08-04 11:20' },
]
export const mockRoles: MockRole[] = [
  { id: 'role-001', name: '系统管理员', description: '管理系统设置、用户、角色和全部资源。', users: 1, permissions: ['全部权限'] },
  {
    id: 'role-002',
    name: '地质分析师',
    description: '查看和分析项目数据，使用 Copilot 与工作流。',
    users: 3,
    permissions: ['项目读写', '空间分析', '知识库检索', '报告生成'],
  },
  { id: 'role-003', name: '普通用户', description: '查看项目与使用基础问答能力。', users: 8, permissions: ['项目查看', '智能问答'] },
]
