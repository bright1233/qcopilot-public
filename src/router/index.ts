import { createRouter, createWebHistory } from 'vue-router'
import { isAuthRequired, getAccessToken } from '@/services/auth.storage'
import LoginView from '@/views/Login/LoginView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/projects' },
    // Keep the public entry point eager so auth redirects do not wait on a
    // second lazy chunk (and remain deterministic during cold-start/error
    // recovery). Feature pages stay lazy-loaded below.
    { path: '/login', component: LoginView },
    { path: '/projects', component: () => import('@/views/Projects/ProjectsView.vue'), meta: { requiresAuth: true } },
    {
      path: '/projects/new',
      component: () => import('@/views/Projects/ProjectCreateView.vue'),
      meta: { title: '新建项目', requiresAuth: true },
    },
    { path: '/project/:projectId', component: () => import('@/views/Workspace/WorkspaceView.vue'), meta: { requiresAuth: true } },
    { path: '/data', component: () => import('@/views/Data/DataView.vue'), meta: { requiresAuth: true } },
    { path: '/data/:section', component: () => import('@/views/Data/DataView.vue'), meta: { requiresAuth: true } },
    { path: '/algorithms', component: () => import('@/views/Algorithm/AlgorithmsView.vue'), meta: { requiresAuth: true } },
    { path: '/algorithms/:algorithmId', component: () => import('@/views/Algorithm/AlgorithmsView.vue'), meta: { requiresAuth: true } },
    { path: '/knowledge', component: () => import('@/views/Knowledge/DatasetListView.vue'), meta: { requiresAuth: true } },
    { path: '/knowledge/create', component: () => import('@/views/Knowledge/DatasetCreateView.vue'), meta: { requiresAuth: true } },
    {
      path: '/knowledge/:knowledgeId',
      redirect: (to) => `/knowledge/${String(to.params.knowledgeId)}/documents`,
      meta: { requiresAuth: true },
    },
    {
      path: '/knowledge/:knowledgeId/documents/:documentId/chunks/review',
      component: () => import('@/views/Knowledge/ChunkReviewView.vue'),
      meta: { requiresAuth: true, title: '分块审阅' },
    },
    {
      path: '/knowledge/:knowledgeId/documents/:documentId',
      component: () => import('@/views/Knowledge/DocumentDetailView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/knowledge/:knowledgeId/pipeline',
      component: () => import('@/views/Knowledge/PipelineEditorView.vue'),
      meta: { requiresAuth: true, title: 'Pipeline 编辑器' },
    },
    {
      path: '/knowledge/:knowledgeId/runs',
      component: () => import('@/views/Knowledge/KnowledgeRunsView.vue'),
      meta: { requiresAuth: true, title: 'Pipeline 运行记录' },
    },
    {
      path: '/knowledge/:knowledgeId/:section',
      component: () => import('@/views/Knowledge/DatasetWorkspaceView.vue'),
      meta: { requiresAuth: true },
    },
    { path: '/workflows', component: () => import('@/views/Workflow/WorkflowsView.vue'), meta: { requiresAuth: true } },
    {
      path: '/workflows/create',
      component: () => import('@/views/Workflow/WorkflowEditorView.vue'),
      meta: { title: '新建工作流', requiresAuth: true },
    },
    {
      path: '/workflows/:workflowId/edit',
      component: () => import('@/views/Workflow/WorkflowEditorView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/workflows/:workflowId/executions',
      component: () => import('@/views/Workflow/WorkflowExecutionsView.vue'),
      meta: { requiresAuth: true },
    },
    { path: '/reports', component: () => import('@/views/Report/ReportsView.vue'), meta: { requiresAuth: true } },
    { path: '/reports/templates', component: () => import('@/views/Report/ReportTemplatesView.vue'), meta: { requiresAuth: true } },
    {
      path: '/reports/templates/create',
      component: () => import('@/views/Report/ReportTemplateEditorView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/reports/templates/:templateId/edit',
      component: () => import('@/views/Report/ReportTemplateEditorView.vue'),
      meta: { requiresAuth: true },
    },
    { path: '/reports/:reportId', component: () => import('@/views/Report/ReportDetailView.vue'), meta: { requiresAuth: true } },
    { path: '/missions', component: () => import('@/views/Mission/MissionsView.vue'), meta: { requiresAuth: true } },
    { path: '/missions/runs/:runId', component: () => import('@/views/Mission/MissionDetailView.vue'), meta: { requiresAuth: true } },
    { path: '/missions/:missionId', component: () => import('@/views/Mission/MissionDetailView.vue'), meta: { requiresAuth: true } },
    { path: '/mcp', component: () => import('@/views/MCP/McpView.vue'), meta: { requiresAuth: true } },
    { path: '/mcp/servers', component: () => import('@/views/MCP/McpView.vue'), meta: { requiresAuth: true } },
    { path: '/mcp/:serverId', component: () => import('@/views/MCP/McpView.vue'), meta: { requiresAuth: true } },
    {
      path: '/settings',
      component: () => import('@/views/Settings/SettingsView.vue'),
      meta: { requiresAuth: true, requiredPermission: 'users.manage' },
    },
    {
      path: '/settings/:section',
      component: () => import('@/views/Settings/SettingsView.vue'),
      meta: { requiresAuth: true, requiredPermission: 'users.manage' },
    },
    { path: '/403', component: () => import('@/views/ForbiddenView.vue'), meta: { requiresAuth: true, title: '无权访问' } },
    { path: '/:pathMatch(.*)*', component: () => import('@/views/NotFoundView.vue'), meta: { requiresAuth: true } },
  ],
})

router.beforeEach((to) => {
  if (isAuthRequired() && to.meta.requiresAuth && !getAccessToken()) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }
  if (isAuthRequired() && to.path === '/login' && getAccessToken()) return '/projects'
  const requiredPermission = to.meta.requiredPermission as string | undefined
  if (isAuthRequired() && requiredPermission) {
    const session = window.localStorage.getItem('qcopilot.auth.session')
    let permissions: string[] = []
    try {
      permissions = session ? ((JSON.parse(session) as { user?: { permissions?: string[] } }).user?.permissions ?? []) : []
    } catch {
      /* malformed session is treated as no permission */
    }
    if (!permissions.includes('*') && !permissions.includes(requiredPermission)) return '/403'
  }
  return true
})

export default router
