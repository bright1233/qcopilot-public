import { defineStore } from 'pinia'
import { getAuthSession, clearAuthSession, isAuthRequired, saveAuthSession, type AuthSession, type AuthUser } from '@/services/auth.storage'
import { getCurrentUser, login, logout, refreshSession } from '@/services/auth.service'
import { clearActiveProjectId } from '@/services/project-context'
import { useCopilotStore } from '@/stores/copilot'
import { useKnowledgeStore } from '@/stores/knowledge'
import { useLayerStore } from '@/stores/layer'
import { useMcpStore } from '@/stores/mcp'
import { useProjectStore } from '@/stores/project'
import { useReportStore } from '@/stores/report'
import { useTaskStore } from '@/stores/task'
import { useWorkflowStore } from '@/stores/workflow'

function resetProjectScopedStores(): void {
  useProjectStore().$reset()
  useLayerStore().$reset()
  useKnowledgeStore().$reset()
  useWorkflowStore().$reset()
  useReportStore().$reset()
  useMcpStore().$reset()
  useTaskStore().$reset()
  useCopilotStore().$reset()
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    session: getAuthSession() as AuthSession | null,
    user: getAuthSession()?.user ?? (null as AuthUser | null),
    initialized: false,
    loading: false,
    error: '',
  }),
  getters: {
    authenticated: (state): boolean => Boolean(state.session?.access_token),
    authRequired: (): boolean => isAuthRequired(),
  },
  actions: {
    async hydrate(): Promise<void> {
      if (this.initialized) return
      if (!this.session?.access_token) {
        this.initialized = true
        return
      }
      try {
        this.user = await getCurrentUser()
        if (this.session) this.session.user = this.user
      } catch {
        if (this.session?.refresh_token) {
          try {
            this.session = await refreshSession(this.session.refresh_token)
            this.user = this.session.user
          } catch {
            this.clear()
          }
        } else this.clear()
      } finally {
        this.initialized = true
      }
    },
    async signIn(identifier: string, password: string, remember = true): Promise<void> {
      this.loading = true
      this.error = ''
      try {
        clearActiveProjectId()
        resetProjectScopedStores()
        this.session = await login(identifier, password, remember)
        this.user = this.session.user
      } catch (error: unknown) {
        this.error = error instanceof Error ? error.message : '登录失败'
        throw error
      } finally {
        this.loading = false
      }
    },
    async signOut(): Promise<void> {
      try {
        await logout(this.session?.refresh_token)
      } finally {
        clearActiveProjectId()
        resetProjectScopedStores()
        this.clear()
      }
    },
    clear(): void {
      clearActiveProjectId()
      clearAuthSession()
      this.session = null
      this.user = null
    },
    sync(session: AuthSession): void {
      saveAuthSession(session)
      this.session = session
      this.user = session.user
    },
  },
})
