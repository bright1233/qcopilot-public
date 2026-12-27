<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { RouterLink } from 'vue-router'
import {
  ApartmentOutlined,
  AppstoreOutlined,
  BellOutlined,
  BookOutlined,
  ClusterOutlined,
  DatabaseOutlined,
  FileTextOutlined,
  QuestionCircleOutlined,
  SettingOutlined,
  BulbOutlined,
} from '@ant-design/icons-vue'
import { useThemeStore } from '@/stores/theme'
import { useProjectStore } from '@/stores/project'
import { useAuthStore } from '@/stores/auth'
import { searchResources, type SearchResult } from '@/services/search.service'
import { getNotifications, markNotificationRead, type NotificationItem } from '@/services/notification.service'
import { formatPermissionLabels, formatRoleLabel } from '@/services/permission-labels'

const route = useRoute()
const router = useRouter()
const themeStore = useThemeStore()
const projectStore = useProjectStore()
const authStore = useAuthStore()

const navItems = [
  { label: '项目工作台', path: '/projects', icon: ApartmentOutlined },
  { label: '数据管理', path: '/data', icon: DatabaseOutlined },
  { label: '算法管理', path: '/algorithms', icon: AppstoreOutlined, permission: 'algorithm.read' },
  { label: '知识库', path: '/knowledge', icon: BookOutlined },
  { label: '工作流', path: '/workflows', icon: ClusterOutlined },
  { label: '报告中心', path: '/reports', icon: FileTextOutlined },
  { label: 'Mission', path: '/missions', icon: ClusterOutlined },
  { label: 'MCP', path: '/mcp', icon: ClusterOutlined },
  { label: '系统管理', path: '/settings', icon: SettingOutlined, permission: 'users.manage' },
]

const visibleNavItems = computed(() => {
  const permissions = authStore.user?.permissions ?? []
  if (!permissions.length || permissions.includes('*')) return navItems
  return navItems.filter((item) => !item.permission || permissions.includes(item.permission))
})

const isActive = (path: string): boolean => {
  if (path === '/projects') return route.path.startsWith('/project') || route.path === '/projects'
  return route.path.startsWith(path)
}

const navTarget = (item: (typeof navItems)[number]): string => {
  if (item.path !== '/projects') return item.path
  const projectId = String(route.params.projectId ?? projectStore.currentProject?.id ?? '')
  return projectId ? `/project/${encodeURIComponent(projectId)}` : '/projects'
}

const activeProjectLabel = computed(() => projectStore.currentProject?.name ?? (route.params.projectId ? '项目加载中…' : '未选择项目'))
const currentUserName = computed(() => authStore.user?.name ?? '未登录')
const currentUserInitial = computed(() => currentUserName.value.slice(0, 1).toUpperCase())
const currentUserRole = computed(() => formatRoleLabel(authStore.user?.role))
const currentUserPermissions = computed(() => formatPermissionLabels(authStore.user?.permissions))
const currentUserStatus = computed(() => (authStore.user?.status === 'enabled' ? '账号正常' : '账号已停用'))
const projectOpen = ref(false)
const searchOpen = ref(false)
const searchQuery = ref('')
const searchLoading = ref(false)
const searchError = ref('')
const searchResults = ref<SearchResult[]>([])
const notificationOpen = ref(false)
const notificationLoading = ref(false)
const notificationError = ref('')
const notifications = ref<NotificationItem[]>([])
const userOpen = ref(false)
const signingOut = ref(false)
const helpOpen = ref(false)
const unreadNotifications = computed(() => notifications.value.filter((item) => !item.read).length)
const focusSearch = (): void => {
  closePopovers('search')
  if (!searchQuery.value) searchOpen.value = false
}

const closePopovers = (except: 'project' | 'search' | 'notification' | 'help' | 'user' | null = null): void => {
  projectOpen.value = except === 'project'
  searchOpen.value = except === 'search'
  notificationOpen.value = except === 'notification'
  helpOpen.value = except === 'help'
  userOpen.value = except === 'user'
}

const toggleProject = (): void => {
  const next = !projectOpen.value
  closePopovers(next ? 'project' : null)
}

const toggleUser = (): void => {
  const next = !userOpen.value
  closePopovers(next ? 'user' : null)
}

const handleShortcut = (event: KeyboardEvent): void => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    closePopovers('search')
    window.setTimeout(() => document.querySelector<HTMLInputElement>('.global-search input')?.focus(), 0)
  }
}

onMounted(() => {
  if (!projectStore.loaded) void projectStore.loadProjects().catch(() => undefined)
  window.addEventListener('keydown', handleShortcut)
})
onBeforeUnmount(() => window.removeEventListener('keydown', handleShortcut))

const selectProject = async (projectId: string): Promise<void> => {
  try {
    await projectStore.setCurrentProject(projectId)
    closePopovers()
    if (route.path.startsWith('/project/')) await router.push(`/project/${projectId}`)
  } catch (error) {
    searchError.value = error instanceof Error ? error.message : '项目切换失败'
  }
}

const runSearch = async (): Promise<void> => {
  const query = searchQuery.value.trim()
  if (!query) {
    searchResults.value = []
    searchOpen.value = false
    return
  }
  searchLoading.value = true
  searchError.value = ''
  searchOpen.value = true
  try {
    searchResults.value = await searchResources(query, projectStore.currentProject?.id)
  } catch (error) {
    searchError.value = error instanceof Error ? error.message : '全局搜索失败'
    searchResults.value = []
  } finally {
    searchLoading.value = false
  }
}

const openNotifications = async (): Promise<void> => {
  const next = !notificationOpen.value
  closePopovers(next ? 'notification' : null)
  if (!notificationOpen.value) return
  notificationLoading.value = true
  notificationError.value = ''
  try {
    notifications.value = await getNotifications(projectStore.currentProject?.id)
  } catch (error) {
    notificationError.value = error instanceof Error ? error.message : '通知加载失败'
    notifications.value = []
  } finally {
    notificationLoading.value = false
  }
}

const readNotification = async (item: NotificationItem): Promise<void> => {
  if (item.read) return
  try {
    await markNotificationRead(item.id)
    item.read = true
  } catch (error) {
    notificationError.value = error instanceof Error ? error.message : '通知状态保存失败'
  }
}

const openSearchResult = (item: SearchResult): void => {
  void router.push(item.path)
  searchOpen.value = false
}

const openNotification = (item: NotificationItem): void => {
  void readNotification(item)
  void router.push(item.path)
  closePopovers()
}

const toggleHelp = (): void => {
  const next = !helpOpen.value
  closePopovers(next ? 'help' : null)
}

const signOut = async (): Promise<void> => {
  if (signingOut.value) return
  signingOut.value = true
  closePopovers()
  try {
    await authStore.signOut()
  } catch {
    // 服务端退出失败不应阻止本地会话清理和返回登录页。
  } finally {
    try {
      await router.replace('/login')
    } finally {
      signingOut.value = false
    }
  }
}
</script>

<template>
  <header class="app-header">
    <RouterLink class="brand" to="/projects">
      <span class="brand-mark"
        ><span class="brand-orbit brand-orbit-one" /><span class="brand-orbit brand-orbit-two" /><span class="brand-core"
      /></span>
      <span class="brand-copy"><strong>QCopilot</strong><small>地矿智能体助手</small></span>
    </RouterLink>

    <button class="header-project" type="button" aria-haspopup="listbox" :aria-expanded="projectOpen" @click="toggleProject">
      <span>{{ activeProjectLabel }}</span>
      <span class="chevron">⌄</span>
    </button>
    <div v-if="projectOpen" class="header-popover project-popover" role="listbox">
      <button
        v-for="project in projectStore.projects"
        :key="project.id"
        type="button"
        role="option"
        :aria-selected="project.id === projectStore.currentProject?.id"
        @click="selectProject(project.id)"
      >
        {{ project.name }}<small>{{ project.status }}</small>
      </button>
      <span v-if="!projectStore.projects.length" class="popover-empty">暂无可访问项目</span>
    </div>

    <div class="global-search">
      <span class="search-icon">⌕</span>
      <input
        v-model="searchQuery"
        type="search"
        aria-label="全局搜索"
        placeholder="搜索项目、数据..."
        @focus="focusSearch"
        @keydown.enter.prevent="runSearch"
      />
      <kbd>Ctrl K</kbd>
      <div v-if="searchOpen" class="header-popover search-popover">
        <span v-if="searchLoading" class="popover-empty">搜索中…</span>
        <span v-else-if="searchError" class="popover-error">{{ searchError }}</span>
        <button v-for="item in searchResults" :key="`${item.type}:${item.id}`" type="button" @click="openSearchResult(item)">
          <strong>{{ item.title }}</strong
          ><small>{{ item.type }} · {{ item.subtitle }}</small>
        </button>
        <span v-if="!searchLoading && !searchError && !searchResults.length" class="popover-empty">按 Enter 执行真实搜索</span>
      </div>
    </div>

    <nav class="main-nav">
      <RouterLink
        v-for="item in visibleNavItems"
        :key="item.path"
        :to="navTarget(item)"
        class="nav-item"
        :class="{ active: isActive(item.path) }"
      >
        <component :is="item.icon" />
        <span>{{ item.label }}</span>
      </RouterLink>
    </nav>

    <div class="header-actions">
      <button class="header-icon has-notice header-action-button" type="button" title="通知" @click="openNotifications">
        <BellOutlined /><i v-if="unreadNotifications">{{ unreadNotifications }}</i>
      </button>
      <div v-if="notificationOpen" class="header-popover notification-popover">
        <strong>任务通知</strong>
        <span v-if="notificationLoading || notificationError || !notifications.length" class="popover-empty">{{
          notificationLoading ? '加载中…' : notificationError || '暂无未读任务通知'
        }}</span>
        <button v-for="item in notifications" :key="item.id" type="button" :class="{ unread: !item.read }" @click="openNotification(item)">
          <b>{{ item.title }}</b
          ><small>{{ item.message }}</small>
        </button>
      </div>
      <button class="header-icon header-action-button" type="button" title="帮助" @click="toggleHelp">
        <QuestionCircleOutlined />
      </button>
      <div v-if="helpOpen" class="header-popover help-popover">
        <strong>快捷键与说明</strong><small>Enter：执行全局搜索</small><small>项目选择器：切换当前项目上下文</small
        ><small>危险操作：由服务端权限与确认策略拦截</small>
      </div>
      <button type="button" class="theme-toggle" :title="themeStore.themeLabel" @click="themeStore.toggle"><BulbOutlined /></button>
      <button class="user-trigger" type="button" aria-haspopup="menu" :aria-expanded="userOpen" @click="toggleUser">
        <span class="user-avatar">{{ currentUserInitial }}</span>
        <span class="user-name">{{ currentUserName }}</span>
        <span class="chevron">⌄</span>
      </button>
      <div v-if="userOpen" class="header-popover user-popover">
        <div class="user-popover-header">
          <span class="user-avatar user-avatar-large">{{ currentUserInitial }}</span>
          <div>
            <strong>{{ currentUserName }}</strong>
            <small>{{ authStore.user?.email ?? '未绑定邮箱' }}</small>
          </div>
        </div>
        <div class="user-meta-row">
          <span>角色</span><b>{{ currentUserRole }}</b>
        </div>
        <div class="user-meta-row">
          <span>状态</span><b class="user-status"><i />{{ currentUserStatus }}</b>
        </div>
        <div class="permission-block">
          <span>权限范围</span>
          <div class="permission-list">
            <em v-for="permission in currentUserPermissions" :key="permission">{{ permission }}</em>
          </div>
        </div>
        <button type="button" class="sign-out-button" :disabled="signingOut" @click="void signOut()">
          {{ signingOut ? '退出中…' : '退出登录' }}
        </button>
      </div>
    </div>
  </header>
</template>

<style scoped lang="scss">
.app-header {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  height: var(--q-header-height);
  padding: 0 18px;
  border-bottom: 1px solid var(--q-header-border);
  background: var(--q-header-bg);
}

.brand {
  display: flex;
  flex: 0 0 158px;
  min-width: 0;
  align-items: center;
  gap: 9px;
}

.brand-mark {
  position: relative;
  display: inline-block;
  width: 35px;
  height: 35px;
  border-radius: 50%;
}

.brand-orbit,
.brand-core {
  position: absolute;
  display: block;
  border-radius: 50%;
}

.brand-orbit-one {
  inset: 3px 2px 6px 3px;
  border: 7px solid #4389f6;
  border-right-color: transparent;
  transform: rotate(35deg);
}

.brand-orbit-two {
  inset: 7px 1px 2px 7px;
  border: 6px solid #42c4e8;
  border-left-color: transparent;
  transform: rotate(-40deg);
}

.brand-core {
  inset: 13px;
  background: #b3eaf1;
}

.brand-copy {
  display: flex;
  flex-direction: column;
  line-height: 1.06;
}

.brand-copy strong {
  color: var(--q-header-text);
  font-size: 20px;
  letter-spacing: -0.02em;
}

.brand-copy small {
  margin-top: 4px;
  color: var(--q-header-text-secondary);
  font-size: 10px;
}

.header-project,
.global-search {
  display: flex;
  align-items: center;
  height: 40px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  background: var(--q-control-bg);
}

.header-project {
  justify-content: space-between;
  flex: 0 1 228px;
  min-width: 0;
  padding: 0 13px;
  color: var(--q-text-primary);
  font-size: 14px;
  cursor: pointer;
  font-family: inherit;
  text-align: left;
  white-space: nowrap;
}

.header-project > span:first-child {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}

.header-project .chevron {
  flex: 0 0 auto;
  margin-left: 8px;
}

.global-search {
  flex: 0 1 360px;
  gap: 10px;
  padding: 0 12px;
  color: var(--q-text-muted);
  font-size: 13px;
}

.global-search input {
  min-width: 0;
  flex: 1;
  border: 0;
  outline: 0;
  color: var(--q-text-primary);
  background: transparent;
  font: inherit;
}
.global-search input::placeholder {
  color: var(--q-text-muted);
}
.header-popover {
  position: absolute;
  top: 51px;
  z-index: 30;
  min-width: 230px;
  padding: 8px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  background: var(--q-popover-bg);
  box-shadow: var(--q-shadow-md);
}
.header-popover button {
  display: flex;
  width: 100%;
  flex-direction: column;
  gap: 3px;
  padding: 9px 10px;
  border: 0;
  border-radius: 5px;
  color: var(--q-text-primary);
  background: transparent;
  text-align: left;
  cursor: pointer;
}
.header-popover button:hover,
.header-popover button.unread {
  background: var(--q-control-hover);
}
.header-popover small {
  color: var(--q-text-secondary);
  font-size: 10px;
  line-height: 1.5;
}
.popover-empty,
.popover-error {
  display: block;
  padding: 13px 10px;
  color: var(--q-text-secondary);
  font-size: 11px;
}
.popover-error {
  color: var(--q-error);
}
.project-popover {
  left: 190px;
}
.project-popover button {
  flex-direction: row;
  align-items: center;
  justify-content: space-between;
}
.search-popover {
  top: 44px;
  right: 0;
  left: 0;
  min-width: 320px;
}
.search-popover strong {
  color: var(--q-text-primary);
  font-size: 12px;
}
.notification-popover {
  right: 113px;
  width: 280px;
}
.notification-popover > strong,
.user-popover > strong,
.help-popover > strong {
  display: block;
  padding: 7px 10px 9px;
  color: var(--q-text-primary);
  font-size: 12px;
}
.user-popover {
  right: 12px;
  width: 270px;
  padding: 10px;
}
.user-popover-header {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 3px 2px 11px;
  border-bottom: 1px solid var(--q-border);
}
.user-popover-header > div {
  min-width: 0;
}
.user-popover-header strong {
  display: block;
  overflow: hidden;
  color: var(--q-text-primary);
  font-size: 13px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.user-popover-header small {
  display: block;
  margin-top: 2px;
  overflow: hidden;
  color: var(--q-text-secondary);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.user-avatar-large {
  flex: 0 0 34px;
  width: 34px;
  height: 34px;
}
.user-meta-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 2px 0;
  color: var(--q-text-secondary);
  font-size: 11px;
}
.user-meta-row b {
  color: var(--q-text-primary);
  font-size: 11px;
  font-weight: 600;
}
.user-status {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.user-status i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--q-success);
}
.permission-block {
  padding: 10px 2px 0;
  color: var(--q-text-secondary);
  font-size: 11px;
}
.permission-list {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 6px;
}
.permission-list em {
  padding: 3px 6px;
  border: 1px solid var(--q-border);
  border-radius: 4px;
  color: var(--q-text-secondary);
  background: var(--q-control-bg);
  font-size: 10px;
  font-style: normal;
}
.user-popover .sign-out-button {
  margin-top: 11px;
  padding: 8px 10px;
  border-top: 1px solid var(--q-border);
  border-radius: 0 0 5px 5px;
  color: var(--q-error);
  background: transparent;
}
.user-popover .sign-out-button:hover {
  color: var(--q-error);
  background: var(--q-error-bg);
}
.user-popover .sign-out-button:disabled {
  color: var(--q-text-muted);
  background: transparent;
  cursor: wait;
}
.user-trigger {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 2px 0 2px 2px;
  border: 0;
  color: var(--q-header-text);
  background: transparent;
  cursor: pointer;
}
.user-trigger:hover .user-name,
.user-trigger[aria-expanded='true'] .user-name {
  color: var(--q-primary-hover);
}
.help-popover {
  right: 83px;
  width: 250px;
}

.search-icon {
  color: var(--q-header-icon);
  font-size: 20px;
  line-height: 1;
}

kbd {
  margin-left: auto;
  color: var(--q-text-muted);
  font-size: 11px;
}

.main-nav {
  display: flex;
  min-width: 0;
  max-width: 100%;
  align-self: stretch;
  margin-left: auto;
  overflow: hidden;
  gap: 2px;
}

.nav-item {
  position: relative;
  display: flex;
  flex: 0 0 auto;
  min-width: 66px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 5px;
  padding: 0 5px;
  color: var(--q-header-text-secondary);
  font-size: 11px;
  transition:
    color 0.2s ease,
    background 0.2s ease;
}

.nav-item :deep(.anticon) {
  color: var(--q-header-icon);
  font-size: 19px;
}

.nav-item:hover,
.nav-item.active {
  color: var(--q-header-active-text);
  background: var(--q-header-active-bg);
}

.nav-item.active::after {
  position: absolute;
  right: 8px;
  bottom: 0;
  left: 8px;
  height: 2px;
  border-radius: 2px 2px 0 0;
  background: var(--q-primary-hover);
  content: '';
}

.nav-item.active :deep(.anticon) {
  color: var(--q-header-active-icon);
}

.header-actions {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 9px;
  padding-left: 10px;
  border-left: 1px solid var(--q-border);
  color: var(--q-header-text-secondary);
}

.header-icon {
  position: relative;
  font-size: 19px;
}

.header-action-button {
  padding: 0;
  border: 0;
  color: inherit;
  background: transparent;
  cursor: pointer;
}
.header-action-button:hover {
  color: var(--q-header-text);
}

.theme-toggle {
  display: grid;
  width: 27px;
  height: 27px;
  place-items: center;
  padding: 0;
  border: 0;
  color: var(--q-header-text-secondary);
  background: transparent;
  cursor: pointer;
}
.theme-toggle:hover {
  color: var(--q-header-text);
}

.header-icon.has-notice i {
  position: absolute;
  top: -10px;
  right: -8px;
  min-width: 17px;
  padding: 1px 4px;
  border-radius: 9px;
  color: var(--q-text-on-primary);
  background: var(--q-error-strong);
  font-size: 10px;
  font-style: normal;
  text-align: center;
}

.user-avatar {
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border: 2px solid var(--q-avatar-border);
  border-radius: 50%;
  color: var(--q-avatar-text);
  background: var(--q-avatar-bg);
  font-size: 12px;
  font-weight: 700;
}

.user-button {
  padding: 0;
  cursor: pointer;
}
.user-menu-toggle {
  padding: 0;
  border: 0;
  background: transparent;
  cursor: pointer;
}

.user-trigger {
  flex: 0 0 auto;
}

.user-trigger:focus-visible,
.theme-toggle:focus-visible,
.header-action-button:focus-visible,
.nav-item:focus-visible {
  outline: 2px solid var(--q-primary-hover);
  outline-offset: -2px;
}

.user-name {
  color: var(--q-header-text);
}

.chevron {
  color: var(--q-text-secondary);
  font-size: 18px;
}

@media (max-width: 1420px) {
  .brand {
    flex-basis: 130px;
  }
  .global-search {
    flex-basis: 250px;
  }
  .nav-item {
    min-width: 58px;
    font-size: 10px;
  }
  .nav-item > span:not(.anticon) {
    display: none;
  }
  .header-project {
    flex-basis: 190px;
  }
}
@media (max-width: 1320px) {
  .header-project {
    display: none;
  }
  .main-nav {
    gap: 0;
  }
  .nav-item {
    min-width: 44px;
    padding: 0 2px;
  }
  .nav-item > span:not(.anticon) {
    display: none;
  }
}
@media (max-width: 1200px) {
  .app-header {
    gap: 7px;
    padding: 0 10px;
  }
  .brand {
    flex-basis: 105px;
  }
  .brand-copy small,
  .user-name {
    display: none;
  }
  .header-project {
    flex-basis: 145px;
  }
  .global-search {
    flex-basis: 180px;
  }
  .main-nav {
    gap: 0;
  }
  .nav-item {
    min-width: 34px;
    padding: 0 3px;
  }
  .nav-item > span:not(.anticon) {
    display: none;
  }
  .header-actions {
    gap: 6px;
    padding-left: 6px;
  }
}
</style>
