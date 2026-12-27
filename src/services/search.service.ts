import { apiGet, isApiMode } from '@/api/client'

export interface SearchResult {
  id: string
  type: string
  title: string
  subtitle: string
  path: string
  project_id?: string | null
}

export async function searchResources(query: string, projectId?: string): Promise<SearchResult[]> {
  if (!isApiMode()) return []
  const response = await apiGet<{ items: SearchResult[] }>(
    `/search?q=${encodeURIComponent(query)}${projectId ? `&project_id=${encodeURIComponent(projectId)}` : ''}`,
  )
  return response.items
}
