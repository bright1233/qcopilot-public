import { mockRoles, mockUsers, type MockRole, type MockUser } from '@/mock/users'
import { apiDelete, apiGet, apiPatch, apiPost, isApiMode } from '@/api/client'
interface ApiUser {
  id: string
  name: string
  email: string
  role: string
  status: string
  last_login: string
}
interface UserPage {
  items: ApiUser[]
  total: number
  page: number
  page_size: number
}
interface ApiRole {
  id: string
  name: string
  description: string
  users: number
  permissions: string[]
}
interface RolePage {
  items: ApiRole[]
  total: number
  page: number
  page_size: number
}
export interface UserListQuery {
  page?: number
  pageSize?: number
}
export interface UserPageResult {
  items: MockUser[]
  total: number
  page: number
  pageSize: number
}
export interface RolePageResult {
  items: MockRole[]
  total: number
  page: number
  pageSize: number
}
const mapUser = (item: ApiUser): MockUser => ({
  id: item.id,
  name: item.name,
  email: item.email,
  role: item.role,
  status: item.status === 'enabled' ? '启用' : '停用',
  lastLogin: item.last_login === '—' ? '从未登录' : item.last_login.replace('T', ' ').slice(0, 19),
})
const mapRole = (item: ApiRole): MockRole => ({ ...item })
export async function getUserPage(query: UserListQuery = {}): Promise<UserPageResult> {
  if (isApiMode()) {
    const page = await apiGet<UserPage>('/users', {
      params: { page: query.page ?? 1, page_size: query.pageSize ?? 20 },
    })
    return { items: page.items.map(mapUser), total: page.total, page: page.page, pageSize: page.page_size }
  }
  const page = query.page ?? 1
  const pageSize = query.pageSize ?? 20
  return { items: [...mockUsers].slice((page - 1) * pageSize, page * pageSize), total: mockUsers.length, page, pageSize }
}

export async function getUsers(): Promise<MockUser[]> {
  return (await getUserPage({ page: 1, pageSize: 100 })).items
}

export async function getRolePage(query: UserListQuery = {}): Promise<RolePageResult> {
  if (isApiMode()) {
    const page = await apiGet<RolePage>('/users/roles', {
      params: { page: query.page ?? 1, page_size: query.pageSize ?? 20 },
    })
    return { items: page.items.map(mapRole), total: page.total, page: page.page, pageSize: page.page_size }
  }
  const page = query.page ?? 1
  const pageSize = query.pageSize ?? 20
  return { items: [...mockRoles].slice((page - 1) * pageSize, page * pageSize), total: mockRoles.length, page, pageSize }
}

export async function getRoles(): Promise<MockRole[]> {
  return (await getRolePage({ page: 1, pageSize: 100 })).items
}
export async function createUser(input: {
  name: string
  email: string
  role: string
  status: MockUser['status']
  initial_password: string
  project_ids?: string[]
  project_role?: 'viewer' | 'editor' | 'owner'
}): Promise<MockUser> {
  if (!isApiMode()) return { ...input, id: `user-${Date.now()}`, lastLogin: '从未登录' }
  return mapUser(
    await apiPost<ApiUser, Record<string, unknown>>('/users', {
      ...input,
      status: input.status === '启用' ? 'enabled' : 'disabled',
    }),
  )
}
export async function resetUserPassword(id: string, newPassword: string): Promise<void> {
  if (!isApiMode()) return
  await apiPost<{ reset: boolean }, { user_id: string; new_password: string }>('/auth/password/reset', {
    user_id: id,
    new_password: newPassword,
  })
}
export async function updateUser(
  id: string,
  input: Partial<{ name: string; email: string; role: string; status: MockUser['status'] }>,
): Promise<MockUser> {
  if (!isApiMode()) return { ...(await getUsers()).find((item) => item.id === id)!, ...input }
  return mapUser(
    await apiPatch<ApiUser, Partial<Record<string, string>>>(`/users/${id}`, {
      ...input,
      status: input.status ? (input.status === '启用' ? 'enabled' : 'disabled') : undefined,
    }),
  )
}
export async function archiveUser(id: string): Promise<MockUser> {
  if (!isApiMode()) {
    return updateUser(id, { status: '停用' })
  }
  return mapUser(await apiPost<ApiUser, Record<string, never>>(`/users/${encodeURIComponent(id)}/archive`, {}))
}
export async function createRole(input: { name: string; description: string; permissions: string[] }): Promise<MockRole> {
  if (!isApiMode()) return { ...input, id: `role-${Date.now()}`, users: 0 }
  return mapRole(await apiPost<ApiRole, typeof input>('/users/roles', input))
}
export async function updateRole(id: string, input: { name?: string; description?: string; permissions?: string[] }): Promise<MockRole> {
  if (!isApiMode()) return { ...(await getRoles()).find((item) => item.id === id)!, ...input }
  return mapRole(await apiPatch<ApiRole, typeof input>(`/users/roles/${id}`, input))
}
export async function deleteRole(id: string): Promise<void> {
  if (isApiMode()) await apiDelete<{ id: string; deleted: boolean }>(`/users/roles/${encodeURIComponent(id)}`)
}
