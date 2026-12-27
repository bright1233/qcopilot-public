export interface AuthUser {
  id: string
  name: string
  email: string
  role: string
  status: string
  permissions: string[]
}

export interface AuthSession {
  access_token: string
  refresh_token: string
  token_type: 'bearer'
  expires_in: number
  user: AuthUser
}

const AUTH_STORAGE_KEY = 'qcopilot.auth.session'

export function getAuthSession(): AuthSession | null {
  try {
    const raw = window.localStorage.getItem(AUTH_STORAGE_KEY)
    return raw ? (JSON.parse(raw) as AuthSession) : null
  } catch {
    return null
  }
}

export function getAccessToken(): string | null {
  return getAuthSession()?.access_token ?? null
}

export function saveAuthSession(session: AuthSession): void {
  window.localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(session))
}

export function clearAuthSession(): void {
  window.localStorage.removeItem(AUTH_STORAGE_KEY)
}

export function isAuthRequired(): boolean {
  return String(import.meta.env.VITE_AUTH_REQUIRED ?? 'true').toLowerCase() === 'true'
}
