import { getAuthSession } from '@/services/auth.storage'

const PROJECT_CONTEXT_KEY = 'qcopilot.project.context'

function scopedKey(): string {
  const userId = getAuthSession()?.user?.id
  return userId ? `${PROJECT_CONTEXT_KEY}.${userId}` : PROJECT_CONTEXT_KEY
}

export function getActiveProjectId(): string | null {
  try {
    return window.localStorage.getItem(scopedKey()) || null
  } catch {
    return null
  }
}

export function setActiveProjectId(projectId: string): void {
  if (!projectId.trim()) return
  try {
    window.localStorage.setItem(scopedKey(), projectId)
    window.localStorage.removeItem(PROJECT_CONTEXT_KEY)
  } catch {
    // The API body remains authoritative for Chat; storage is only a header hint.
  }
}

export function clearActiveProjectId(): void {
  try {
    window.localStorage.removeItem(scopedKey())
    window.localStorage.removeItem(PROJECT_CONTEXT_KEY)
  } catch {
    // Ignore storage failures; the current page state is still valid.
  }
}
