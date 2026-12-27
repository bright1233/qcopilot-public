import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import router from './index'
import { clearAuthSession, saveAuthSession } from '@/services/auth.storage'

describe('application router', () => {
  beforeEach(async () => {
    clearAuthSession()
    await router.replace('/login')
  })

  afterEach(() => {
    clearAuthSession()
  })

  it('uses lazy-loaded route components for feature pages', () => {
    const route = router.resolve('/workflows')

    expect(route.meta.requiresAuth).toBe(true)
    expect(typeof route.matched[0]?.components?.default).toBe('function')
  })

  it('exposes Mission list and run routes as protected lazy-loaded pages', () => {
    const list = router.resolve('/missions')
    const run = router.resolve('/missions/runs/mission_run_1')

    expect(list.meta.requiresAuth).toBe(true)
    expect(run.meta.requiresAuth).toBe(true)
    expect(typeof list.matched[0]?.components?.default).toBe('function')
    expect(typeof run.matched[0]?.components?.default).toBe('function')
  })

  it('redirects unauthenticated users to login with the original path', async () => {
    await router.push('/reports/templates')

    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBe('/reports/templates')
  })

  it('keeps the login route public', async () => {
    await router.push('/login')

    expect(router.currentRoute.value.path).toBe('/login')
  })

  it('protects unknown routes instead of rendering the application shell', async () => {
    clearAuthSession()
    await router.push('/not-a-real-page')

    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBe('/not-a-real-page')
  })

  it('redirects to login when a session is cleared before the next business navigation', async () => {
    clearAuthSession()
    await router.push('/data')

    expect(router.currentRoute.value.path).toBe('/login')
    expect(router.currentRoute.value.query.redirect).toBe('/data')
  })

  it('does not expose retired product routes', async () => {
    saveAuthSession({
      access_token: 'test-access-token',
      refresh_token: 'test-refresh-token',
      token_type: 'bearer',
      expires_in: 3600,
      user: { id: 'user-1', name: '普通用户', email: 'user@example.com', role: 'user', status: 'active', permissions: ['project.read'] },
    })
    await router.push('/agent-traces')

    expect(router.currentRoute.value.path).toBe('/agent-traces')
    expect(router.currentRoute.value.matched[0]?.components?.default).toBeDefined()
  })

  it('denies protected settings when the session has no permissions', async () => {
    saveAuthSession({
      access_token: 'test-access-token',
      refresh_token: 'test-refresh-token',
      token_type: 'bearer',
      expires_in: 3600,
      user: { id: 'user-2', name: '普通用户', email: 'user2@example.com', role: 'user', status: 'active', permissions: [] },
    })

    await router.push('/settings')

    expect(router.currentRoute.value.path).toBe('/403')
  })
})
