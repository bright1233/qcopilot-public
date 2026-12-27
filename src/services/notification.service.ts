import { apiGet, apiPatch, isApiMode } from '@/api/client'

export interface NotificationItem {
  id: string
  project_id: string
  title: string
  message: string
  status: string
  read: boolean
  created_at: string
  path: string
}

export async function getNotifications(projectId?: string): Promise<NotificationItem[]> {
  if (!isApiMode()) return []
  const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
  const response = await apiGet<{ items: NotificationItem[] }>(`/notifications${query}`)
  return response.items
}

export async function markNotificationRead(id: string): Promise<void> {
  if (isApiMode()) await apiPatch(`/notifications/${encodeURIComponent(id)}/read`, {})
}
