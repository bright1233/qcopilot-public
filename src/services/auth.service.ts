import { apiGet, apiPost, isApiMode } from '@/api/client'
import { clearAuthSession, saveAuthSession, type AuthSession, type AuthUser } from '@/services/auth.storage'

interface ApiEnvelopeUser {
  id: string
  name: string
  email: string
  role: string
  status: string
  permissions: string[]
}

export async function login(identifier: string, password: string, remember = true): Promise<AuthSession> {
  if (!isApiMode()) throw new Error('登录需要 API 模式')
  const session = await apiPost<AuthSession, { identifier: string; password: string; remember: boolean }>('/auth/login', {
    identifier,
    password,
    remember,
  })
  saveAuthSession(session)
  return session
}

export async function getCurrentUser(): Promise<AuthUser> {
  const user = await apiGet<ApiEnvelopeUser>('/auth/me')
  return user
}

export async function logout(refreshToken?: string): Promise<void> {
  if (isApiMode()) {
    await apiPost<{ logged_out: boolean }, { refresh_token?: string }>('/auth/logout', {
      refresh_token: refreshToken,
    })
  }
  clearAuthSession()
}

export async function refreshSession(refreshToken: string): Promise<AuthSession> {
  const session = await apiPost<AuthSession, { refresh_token: string }>('/auth/refresh', { refresh_token: refreshToken })
  saveAuthSession(session)
  return session
}
