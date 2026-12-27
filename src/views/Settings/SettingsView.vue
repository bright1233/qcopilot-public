<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiOutlined, SettingOutlined, TeamOutlined, ToolOutlined, UserOutlined } from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import {
  archiveUser,
  createRole,
  createUser,
  deleteRole,
  getRolePage,
  getUserPage,
  resetUserPassword,
  updateRole,
  updateUser,
} from '@/services/user.service'
import type { MockRole, MockUser } from '@/mock/users'
import {
  getRunGovernance,
  getRuntimeDiagnostics,
  reconcileRuns,
  type RunGovernanceSnapshot,
  type RuntimeDiagnostics,
  type RuntimeReadinessItem,
} from '@/services/runtime.service'
import { getModelConfig, testModelProvider, type ModelConfigView } from '@/services/model.service'
import { getSystemSettings, updateSystemSettings, type SystemSettingsView } from '@/services/system-settings.service'
import { useAuthStore } from '@/stores/auth'
import { getProjects } from '@/services/project.service'
import type { Project } from '@/types'

const active = ref('模型配置')
const route = useRoute()
const router = useRouter()
const settingsSlugs: Record<string, string> = { 模型配置: 'models', 用户: 'users', 角色: 'roles', 运行诊断: 'runtime', 系统设置: 'system' }
const settingsBySlug = Object.fromEntries(Object.entries(settingsSlugs).map(([label, slug]) => [slug, label])) as Record<string, string>
active.value = settingsBySlug[String(route.params.section)] ?? active.value
const authStore = useAuthStore()
const users = ref<MockUser[]>([])
const roles = ref<MockRole[]>([])
const projects = ref<Project[]>([])
const userPage = ref(1)
const rolePage = ref(1)
const userTotal = ref(0)
const roleTotal = ref(0)
const settingsPageSize = 20
const userModalOpen = ref(false)
const resetPasswordModalOpen = ref(false)
const roleModalOpen = ref(false)
const editingUserId = ref<string | null>(null)
const editingRoleId = ref<string | null>(null)
const diagnostics = ref<RuntimeDiagnostics | null>(null)
const diagnosticsLoading = ref(false)
const diagnosticsError = ref('')
const runGovernance = ref<RunGovernanceSnapshot | null>(null)
const reconcileMessage = ref('')
const reconcileLoading = ref(false)
const dataError = ref('')
const modelConfig = ref<ModelConfigView | null>(null)
const modelLoading = ref(false)
const modelError = ref('')
const modelTestState = ref<Record<string, string>>({})
const systemSettings = ref<SystemSettingsView | null>(null)
const systemSettingsLoading = ref(false)
const systemSettingsError = ref('')
const systemSettingsSaved = ref(false)
const userForm = ref({
  name: '',
  email: '',
  role: '普通用户',
  status: '启用' as MockUser['status'],
  projectIds: [] as string[],
  projectRole: 'viewer' as 'viewer' | 'editor' | 'owner',
})
const initialPassword = ref('')
const resetPasswordUser = ref<MockUser | null>(null)
const resetPasswordValue = ref('')
const passwordMinLength = 8
const permissionOptions = [
  { label: '公共项目查看', value: 'projects.read.all' },
  { label: '数据查看', value: 'data.read' },
  { label: '图层查看', value: 'layers.read' },
  { label: '知识库查看', value: 'knowledge.read' },
  { label: '工作流查看', value: 'workflow.read' },
  { label: '算法查看', value: 'algorithm.read' },
  { label: '算法管理', value: 'algorithm.manage' },
  { label: '报告查看', value: 'report.read' },
  { label: '智能问答', value: 'copilot.use' },
]
const roleForm = ref({ name: '', description: '', permissions: ['projects.read.all', 'copilot.use'] as string[] })
watch(active, (value) => {
  const slug = settingsSlugs[value]
  if (slug && route.path !== `/settings/${slug}`) void router.replace(`/settings/${slug}`)
})
watch(
  () => route.params.section,
  (value) => {
    const next = settingsBySlug[String(value ?? '')]
    if (next && next !== active.value) active.value = next
  },
)

const loadUsers = async (page = userPage.value): Promise<void> => {
  const result = await getUserPage({ page, pageSize: settingsPageSize })
  users.value = result.items
  userPage.value = result.page
  userTotal.value = result.total
}
const loadRoles = async (page = rolePage.value): Promise<void> => {
  const result = await getRolePage({ page, pageSize: settingsPageSize })
  roles.value = result.items
  rolePage.value = result.page
  roleTotal.value = result.total
}

onMounted(async () => {
  try {
    await Promise.all([loadUsers(1), loadRoles(1), getProjects().then((items) => (projects.value = items))])
  } catch (error: unknown) {
    dataError.value = error instanceof Error ? error.message : '用户与角色加载失败'
  }
  await Promise.all([loadDiagnostics(), loadModelConfig(), loadSystemSettings()])
})
const loadModelConfig = async (): Promise<void> => {
  modelLoading.value = true
  modelError.value = ''
  try {
    modelConfig.value = await getModelConfig()
  } catch (error: unknown) {
    modelError.value = error instanceof Error ? error.message : '模型配置加载失败'
  } finally {
    modelLoading.value = false
  }
}
const testProvider = async (provider: string): Promise<void> => {
  modelTestState.value = { ...modelTestState.value, [provider]: '测试中' }
  try {
    const result = await testModelProvider(provider)
    modelTestState.value = {
      ...modelTestState.value,
      [provider]: result.status === 'PASS' ? `可用 · ${result.latency_ms}ms` : (result.reason ?? result.status),
    }
  } catch (error: unknown) {
    modelTestState.value = { ...modelTestState.value, [provider]: error instanceof Error ? error.message : '测试失败' }
  }
}
const loadDiagnostics = async (): Promise<void> => {
  diagnosticsLoading.value = true
  diagnosticsError.value = ''
  try {
    const [runtime, governance] = await Promise.all([getRuntimeDiagnostics(), getRunGovernance()])
    diagnostics.value = runtime
    runGovernance.value = governance
  } catch (error: unknown) {
    diagnosticsError.value = error instanceof Error ? error.message : 'Runtime 诊断请求失败'
  } finally {
    diagnosticsLoading.value = false
  }
}
const runReconcile = async (dryRun: boolean): Promise<void> => {
  reconcileLoading.value = true
  reconcileMessage.value = ''
  try {
    const result = await reconcileRuns(dryRun)
    reconcileMessage.value = dryRun
      ? `检查完成：发现 ${result.workflow_expired} 个异常工作流、${result.task_expired} 个异常任务。`
      : `回收完成：处理 ${result.workflow_recovered} 个工作流、${result.node_expired} 个节点和 ${result.task_expired} 个任务。`
    runGovernance.value = await getRunGovernance()
  } catch (error: unknown) {
    diagnosticsError.value = error instanceof Error ? error.message : '运行回收失败'
  } finally {
    reconcileLoading.value = false
  }
}
const loadSystemSettings = async (): Promise<void> => {
  systemSettingsLoading.value = true
  systemSettingsError.value = ''
  try {
    systemSettings.value = await getSystemSettings()
  } catch (error: unknown) {
    systemSettingsError.value = error instanceof Error ? error.message : '系统设置加载失败'
  } finally {
    systemSettingsLoading.value = false
  }
}
const saveSystemSettings = async (): Promise<void> => {
  if (!systemSettings.value) return
  systemSettingsLoading.value = true
  systemSettingsError.value = ''
  systemSettingsSaved.value = false
  try {
    systemSettings.value = await updateSystemSettings(systemSettings.value.values)
    systemSettingsSaved.value = true
  } catch (error: unknown) {
    systemSettingsError.value = error instanceof Error ? error.message : '系统设置保存失败'
  } finally {
    systemSettingsLoading.value = false
  }
}
const statusText = (status: string): string =>
  ({ ready: '可用', degraded: '降级', unavailable: '不可用', disabled: '已禁用', unknown: '未知' })[status] ?? status
const runtimeLabel = (item: RuntimeReadinessItem): string =>
  ({
    data_query: '智能问数',
    rag: '知识检索',
    workflow: 'GIS 工作流',
    workflow_qgis: 'QGIS 原生分析',
    report: 'Word 报告',
    mcp: 'MCP Gateway',
  })[item.runtime_id] ?? item.runtime_id
const openUserModal = (user?: MockUser): void => {
  editingUserId.value = user?.id ?? null
  initialPassword.value = ''
  userForm.value = user
    ? { name: user.name, email: user.email, role: user.role, status: user.status, projectIds: [], projectRole: 'viewer' }
    : { name: '', email: '', role: '普通用户', status: '启用', projectIds: [], projectRole: 'viewer' }
  userModalOpen.value = true
}
const saveUser = async (): Promise<void> => {
  if (!userForm.value.name.trim() || !userForm.value.email.trim()) {
    dataError.value = '请填写用户姓名和邮箱'
    return
  }
  if (!editingUserId.value && initialPassword.value.length < passwordMinLength) {
    dataError.value = `新用户初始密码至少需要 ${passwordMinLength} 位`
    return
  }
  try {
    const saved = editingUserId.value
      ? await updateUser(editingUserId.value, {
          name: userForm.value.name,
          email: userForm.value.email,
          role: userForm.value.role,
          status: userForm.value.status,
        })
      : await createUser({
          name: userForm.value.name,
          email: userForm.value.email,
          role: userForm.value.role,
          status: userForm.value.status,
          initial_password: initialPassword.value,
          project_ids: userForm.value.projectIds,
          project_role: userForm.value.projectRole,
        })
    if (editingUserId.value) {
      const index = users.value.findIndex((item) => item.id === editingUserId.value)
      if (index >= 0) users.value[index] = saved
    } else await loadUsers(1)
    userModalOpen.value = false
    dataError.value = ''
  } catch (error: unknown) {
    dataError.value = error instanceof Error ? error.message : '用户保存失败'
  }
}
const openResetPasswordModal = (user: MockUser): void => {
  resetPasswordUser.value = user
  resetPasswordValue.value = ''
  resetPasswordModalOpen.value = true
}
const saveResetPassword = async (): Promise<void> => {
  if (!resetPasswordUser.value || resetPasswordValue.value.length < passwordMinLength) {
    dataError.value = `新密码至少需要 ${passwordMinLength} 位`
    return
  }
  try {
    await resetUserPassword(resetPasswordUser.value.id, resetPasswordValue.value)
    resetPasswordModalOpen.value = false
    dataError.value = ''
  } catch (error: unknown) {
    dataError.value = error instanceof Error ? error.message : '密码重置失败'
  }
}
const toggleUserStatus = async (user: MockUser): Promise<void> => {
  try {
    const saved = user.status === '启用' ? await archiveUser(user.id) : await updateUser(user.id, { status: '启用' })
    const index = users.value.findIndex((item) => item.id === user.id)
    if (index >= 0) users.value[index] = saved
    dataError.value = ''
  } catch (error: unknown) {
    dataError.value = error instanceof Error ? error.message : '用户状态更新失败'
  }
}
const openRoleModal = (role?: MockRole): void => {
  editingRoleId.value = role?.id ?? null
  roleForm.value = role
    ? {
        name: role.name,
        description: role.description,
        permissions: role.permissions.filter((permission) => permissionOptions.some((item) => item.value === permission)),
      }
    : { name: '', description: '', permissions: ['projects.read.all', 'copilot.use'] }
  roleModalOpen.value = true
}
const saveRole = async (): Promise<void> => {
  if (!roleForm.value.name.trim()) {
    dataError.value = '请输入角色名称'
    return
  }
  const permissions = roleForm.value.permissions
  try {
    const saved = editingRoleId.value
      ? await updateRole(editingRoleId.value, { name: roleForm.value.name, description: roleForm.value.description, permissions })
      : await createRole({ name: roleForm.value.name, description: roleForm.value.description, permissions })
    if (editingRoleId.value) {
      const index = roles.value.findIndex((item) => item.id === editingRoleId.value)
      if (index >= 0) roles.value[index] = saved
    } else await loadRoles(1)
    roleModalOpen.value = false
    dataError.value = ''
  } catch (error: unknown) {
    dataError.value = error instanceof Error ? error.message : '角色保存失败'
  }
}
const removeRole = async (role: MockRole): Promise<void> => {
  if (role.users > 0 || role.name === '系统管理员') return
  if (!window.confirm(`确认删除角色“${role.name}”吗？`)) return
  try {
    await deleteRole(role.id)
    roles.value = roles.value.filter((item) => item.id !== role.id)
    dataError.value = ''
  } catch (error: unknown) {
    dataError.value = error instanceof Error ? error.message : '角色删除失败'
  }
}
</script>

<template>
  <AppLayout>
    <div class="settings-page">
      <aside class="settings-nav panel">
        <h2>系统管理</h2>
        <button
          v-for="item in [
            { name: '模型配置', icon: ApiOutlined },
            { name: '用户', icon: UserOutlined },
            { name: '角色', icon: TeamOutlined },
            { name: '运行诊断', icon: ToolOutlined },
            { name: '系统设置', icon: SettingOutlined },
          ]"
          :key="item.name"
          type="button"
          :class="{ active: active === item.name }"
          @click="active = item.name"
        >
          <component :is="item.icon" />{{ item.name }}
        </button>
      </aside>
      <section class="settings-content">
        <PageHeader eyebrow="SYSTEM / 07" :title="active" description="管理 QCopilot 的模型、用户角色与基础系统参数。" />
        <a-alert v-if="dataError" type="error" :message="dataError" show-icon closable @close="dataError = ''" />
        <div class="settings-card panel">
          <template v-if="active === '模型配置'"
            ><div class="diagnostics-head">
              <div>
                <h3>模型提供商</h3>
                <p>配置由服务端读取，前端只显示脱敏状态，不回显 API Key。</p>
              </div>
              <a-button :loading="modelLoading" @click="loadModelConfig">刷新配置</a-button>
            </div>
            <a-alert v-if="modelError" type="error" :message="modelError" show-icon />
            <div v-if="modelConfig" class="model-provider-list">
              <div v-for="provider in modelConfig.providers" :key="provider.name" class="model-row">
                <div>
                  <strong>{{ provider.name }}</strong>
                </div>
                <StatusTag :value="provider.configured ? '已配置' : '未配置'" /><a-button
                  size="small"
                  :loading="modelTestState[provider.name] === '测试中'"
                  @click="testProvider(provider.name)"
                  >测试</a-button
                ><small>{{ modelTestState[provider.name] ?? '' }}</small>
              </div>
            </div></template
          >
          <template v-else-if="active === '用户'"
            ><div class="list-head">
              <h3>用户列表</h3>
              <a-button type="primary" @click="openUserModal()">＋ 新建用户</a-button>
            </div>
            <table v-if="users.length">
              <thead>
                <tr>
                  <th>用户名</th>
                  <th>邮箱</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th>最近登录</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="user in users" :key="user.id">
                  <td>{{ user.name }}</td>
                  <td>{{ user.email }}</td>
                  <td>{{ user.role }}</td>
                  <td><StatusTag :value="user.status" /></td>
                  <td>{{ user.lastLogin }}</td>
                  <td>
                    <a-button size="small" @click="openUserModal(user)">编辑</a-button
                    ><a-button size="small" @click="openResetPasswordModal(user)">重置密码</a-button
                    ><a-button
                      size="small"
                      :danger="user.status === '启用'"
                      :disabled="user.id === authStore.user?.id"
                      @click="toggleUserStatus(user)"
                      >{{ user.status === '启用' ? '停用' : '启用' }}</a-button
                    >
                  </td>
                </tr>
              </tbody>
            </table>
            <div v-else class="empty-settings">数据库中暂无用户，请先创建用户。</div>
            <div v-if="userTotal > 0" class="settings-pagination">
              <a-pagination
                v-model:current="userPage"
                :total="userTotal"
                :page-size="settingsPageSize"
                show-quick-jumper
                @change="loadUsers"
              /></div
          ></template>
          <template v-else-if="active === '角色'"
            ><div class="list-head">
              <h3>角色与权限</h3>
              <a-button type="primary" @click="openRoleModal()">＋ 新建角色</a-button>
            </div>
            <div v-if="roles.length" class="role-grid">
              <div v-for="role in roles" :key="role.id" class="role-card">
                <div>
                  <strong>{{ role.name }}</strong
                  ><span>{{ role.users }} 个用户</span>
                </div>
                <p>{{ role.description }}</p>
                <div class="role-permissions">
                  <em v-for="permission in role.permissions" :key="permission">{{ permission }}</em>
                </div>
                <a-button size="small" @click="openRoleModal(role)">编辑权限</a-button
                ><a-button size="small" danger :disabled="role.users > 0 || role.name === '系统管理员'" @click="removeRole(role)"
                  >删除</a-button
                >
              </div>
            </div>
            <div v-else class="empty-settings">数据库中暂无角色，请先创建角色。</div>
            <div v-if="roleTotal > 0" class="settings-pagination">
              <a-pagination
                v-model:current="rolePage"
                :total="roleTotal"
                :page-size="settingsPageSize"
                show-quick-jumper
                @change="loadRoles"
              /></div
          ></template>
          <template v-else-if="active === '运行诊断'"
            ><div class="diagnostics-head">
              <div>
                <h3>Runtime 可用性</h3>
                <p>业务状态来自后端 `/ready` 合约；前端不使用 ping 推断可用性。</p>
              </div>
              <a-button :loading="diagnosticsLoading" @click="loadDiagnostics">刷新诊断</a-button>
            </div>
            <a-alert v-if="diagnosticsError" type="error" :message="diagnosticsError" show-icon />
            <div v-if="diagnostics" class="diagnostics-summary">
              <StatusTag :value="statusText(diagnostics.platform.status)" /><span>{{ diagnostics.platform.reason }}</span
              ><small
                >契约 {{ diagnostics.readiness_contract_version }} · {{ diagnostics.capability_snapshot_checked_at ?? '未探测' }}</small
              >
            </div>
            <div v-if="runGovernance" class="run-governance-card">
              <div>
                <h3>任务与工作流治理</h3>
                <p>
                  租约 {{ runGovernance.lease_seconds }} 秒 · 活跃工作流 {{ runGovernance.workflow_active }} · 活跃任务
                  {{ runGovernance.task_active }}
                </p>
                <small>
                  异常工作流 {{ runGovernance.workflow_expired }} · 异常任务 {{ runGovernance.task_expired }} · 过期确认
                  {{ runGovernance.expired_confirmation_present ? '存在' : '无' }}
                </small>
              </div>
              <a-space>
                <a-button :loading="reconcileLoading" @click="runReconcile(true)">只检查</a-button>
                <a-button
                  danger
                  :disabled="!runGovernance.workflow_expired && !runGovernance.task_expired"
                  :loading="reconcileLoading"
                  @click="runReconcile(false)"
                  >执行回收</a-button
                >
              </a-space>
            </div>
            <a-alert v-if="reconcileMessage" type="success" :message="reconcileMessage" show-icon />
            <div v-if="diagnostics" class="runtime-grid">
              <div v-for="item in Object.values(diagnostics.runtimes)" :key="item.runtime_id" class="runtime-item">
                <div>
                  <strong>{{ runtimeLabel(item) }}</strong
                  ><small>{{ item.selected_route ?? '未选择路由' }}</small>
                </div>
                <StatusTag :value="statusText(item.status)" />
                <p>{{ item.reason }}</p>
                <small v-if="item.missing_capabilities.length">缺失：{{ item.missing_capabilities.join('、') }}</small>
              </div>
            </div>
            <div v-if="diagnostics" class="worker-table">
              <h3>Worker 能力（管理员视图）</h3>
              <table>
                <thead>
                  <tr>
                    <th>Worker</th>
                    <th>Queue</th>
                    <th>心跳</th>
                    <th>能力</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="worker in diagnostics.workers" :key="worker.queue">
                    <td>{{ worker.worker_name }}</td>
                    <td>
                      <code>{{ worker.queue }}</code>
                    </td>
                    <td><StatusTag :value="worker.heartbeat ? '可用' : '不可用'" /></td>
                    <td>
                      {{
                        worker.capabilities.map((capability) => `${capability.capability_id}:${statusText(capability.status)}`).join('、')
                      }}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div></template
          >
          <template v-else
            ><div class="system-settings">
              <div class="diagnostics-head">
                <div>
                  <h3>系统设置</h3>
                  <p>仅保存非敏感的用户偏好；API Key、密码和连接凭据不在此页面写入。</p>
                </div>
                <a-button :loading="systemSettingsLoading" @click="loadSystemSettings">刷新设置</a-button>
              </div>
              <a-alert v-if="systemSettingsError" type="error" :message="systemSettingsError" show-icon /><a-alert
                v-if="systemSettingsSaved"
                type="success"
                message="设置已保存到服务端"
                show-icon
              /><template v-if="systemSettings"
                ><a-form layout="vertical"
                  ><a-form-item label="任务状态栏"
                    ><a-switch
                      v-model:checked="systemSettings.values.task_status_bar_enabled"
                      checked-children="启用"
                      un-checked-children="关闭" /></a-form-item
                  ><a-form-item label="自动保存间隔（秒）"
                    ><a-input-number v-model:value="systemSettings.values.autosave_interval_seconds" :min="5" :max="3600" /></a-form-item
                  ><a-form-item label="危险操作确认"
                    ><a-select
                      v-model:value="systemSettings.values.dangerous_confirmation_mode"
                      :options="[
                        { label: '始终需要确认', value: 'mandatory' },
                        { label: '遵循工具策略', value: 'policy' },
                      ]" /></a-form-item
                  ><a-button type="primary" :loading="systemSettingsLoading" @click="saveSystemSettings">保存设置</a-button></a-form
                ></template
              >
              <div v-else-if="!systemSettingsLoading" class="empty-settings">服务端尚未返回系统设置。</div>
            </div></template
          >
        </div>
      </section>
    </div>
    <a-modal
      v-model:open="userModalOpen"
      :title="editingUserId ? '编辑用户' : '新建用户'"
      ok-text="保存用户"
      cancel-text="取消"
      @ok="saveUser"
      ><a-form layout="vertical"
        ><a-form-item label="用户名"><a-input v-model:value="userForm.name" /></a-form-item
        ><a-form-item label="邮箱"><a-input v-model:value="userForm.email" /></a-form-item
        ><a-form-item label="角色"
          ><a-select v-model:value="userForm.role" :options="roles.map((role) => ({ label: role.name, value: role.name }))" /></a-form-item
        ><a-form-item label="状态"
          ><a-select v-model:value="userForm.status" :options="['启用', '停用'].map((value) => ({ label: value, value }))" /></a-form-item
        ><template v-if="!editingUserId"
          ><a-form-item label="可访问项目"
            ><a-select
              v-model:value="userForm.projectIds"
              mode="multiple"
              placeholder="不选择表示按角色默认范围查看"
              :options="projects.map((project) => ({ label: project.name, value: project.id }))" /></a-form-item
          ><a-form-item label="项目成员级别"
            ><a-select
              v-model:value="userForm.projectRole"
              :options="[
                { label: '只读成员', value: 'viewer' },
                { label: '项目编辑者', value: 'editor' },
                { label: '项目负责人', value: 'owner' },
              ]" /></a-form-item></template
        ><a-form-item v-if="!editingUserId" label="初始密码"
          ><a-input-password
            v-model:value="initialPassword"
            :placeholder="`至少 ${passwordMinLength} 位；不会回显或保存到前端`" /></a-form-item></a-form
    ></a-modal>
    <a-modal
      v-model:open="resetPasswordModalOpen"
      :title="`重置密码：${resetPasswordUser?.name ?? ''}`"
      ok-text="确认重置"
      cancel-text="取消"
      @ok="saveResetPassword"
      ><a-form layout="vertical"
        ><a-form-item label="新密码"
          ><a-input-password v-model:value="resetPasswordValue" :placeholder="`至少 ${passwordMinLength} 位`" /></a-form-item></a-form
    ></a-modal>
    <a-modal
      v-model:open="roleModalOpen"
      :title="editingRoleId ? '编辑角色' : '新建角色'"
      ok-text="保存角色"
      cancel-text="取消"
      @ok="saveRole"
      ><a-form layout="vertical"
        ><a-form-item label="角色名称"><a-input v-model:value="roleForm.name" /></a-form-item
        ><a-form-item label="角色描述"><a-textarea v-model:value="roleForm.description" :rows="3" /></a-form-item
        ><a-form-item label="权限范围"
          ><a-checkbox-group v-model:value="roleForm.permissions" :options="permissionOptions" /></a-form-item></a-form
    ></a-modal>
  </AppLayout>
</template>

<style scoped lang="scss">
.settings-page {
  display: grid;
  height: 100%;
  min-height: 0;
  grid-template-columns: var(--q-sidebar-width) minmax(0, 1fr);
  gap: var(--q-space-4);
  padding: var(--q-space-4);
}
.settings-nav,
.settings-content {
  min-height: 0;
  overflow: auto;
  padding: var(--q-space-5) var(--q-space-4);
  box-shadow: none;
}
.settings-nav h2 {
  margin: 0 0 20px 7px;
  font-size: 18px;
}
.settings-nav button {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 10px;
  padding: 12px;
  border: 0;
  border-radius: 6px;
  color: var(--q-text-secondary);
  background: transparent;
  text-align: left;
  cursor: pointer;
}
.settings-nav button.active,
.settings-nav button:hover {
  color: var(--q-text-on-primary);
  background: var(--q-sidebar-item-active);
}
.settings-content {
  padding: var(--q-space-5) clamp(20px, 4vw, 48px);
}
.settings-content :deep(.page-header),
.settings-card {
  width: 100%;
  max-width: var(--q-page-max);
}
.settings-card {
  padding: 22px;
  box-shadow: none;
}
.settings-card h3,
.list-head h3 {
  margin: 0 0 16px;
  color: var(--q-text-primary);
  font-size: 14px;
}
.model-row {
  display: flex;
  align-items: center;
  gap: 13px;
  padding: 14px 0;
  border-bottom: 1px solid var(--q-border);
}
.model-row > div {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 4px;
}
.model-row strong {
  color: var(--q-text-body);
}
.model-row span {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.settings-card > h3:nth-of-type(2) {
  margin-top: 25px;
}
.settings-card :deep(.ant-form-item) {
  max-width: 520px;
  margin-bottom: 15px;
}
.settings-card :deep(.ant-form-item-label > label),
.system-settings label {
  color: var(--q-text-body);
  font-size: 12px;
}
.form-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 20px;
}
.form-actions span {
  color: var(--q-success);
  font-size: var(--q-meta-size);
}
.list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.settings-card table {
  width: 100%;
  border-collapse: collapse;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
.settings-card th,
.settings-card td {
  padding: 13px 8px;
  border-bottom: 1px solid var(--q-border);
  text-align: left;
}
.settings-card th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
}
.settings-card td .ant-btn {
  margin-right: 4px;
  padding: 0 5px;
  font-size: var(--q-meta-size);
}
.settings-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
.role-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 12px;
}
.role-card {
  padding: 15px;
  border: 1px solid var(--q-border);
  border-radius: 7px;
  background: var(--q-bg-surface-raised);
}
.role-card > div {
  display: flex;
  justify-content: space-between;
}
.role-card strong {
  color: var(--q-text-primary);
}
.role-card span {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.role-card p {
  min-height: 32px;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
  line-height: 1.6;
}
.role-permissions {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-bottom: 12px;
}
.role-permissions em {
  padding: 3px 5px;
  border-radius: 3px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: var(--q-meta-size);
  font-style: normal;
}
.system-settings {
  max-width: 720px;
}
.system-settings h3 {
  margin-bottom: 22px;
}
.system-settings :deep(.ant-form-item) {
  display: grid;
  grid-template-columns: 180px minmax(260px, 1fr);
  align-items: center;
  gap: 20px;
  margin-bottom: 16px;
}
.system-settings :deep(.ant-form-item-label) {
  padding: 0;
}
.system-settings :deep(.ant-form-item-control) {
  min-width: 0;
}
.system-settings :deep(.ant-input-number),
.system-settings :deep(.ant-select) {
  width: 100%;
  max-width: 320px;
}
.system-settings > .ant-btn {
  margin-left: 200px;
}
.system-settings label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 17px 0;
}
.system-settings .ant-select,
.system-settings .ant-input {
  width: 260px;
  margin-left: 20px;
}
.system-settings :deep(.ant-form-item-row) {
  display: grid;
  grid-template-columns: 180px minmax(260px, 1fr);
  align-items: center;
  gap: 20px;
}
.diagnostics-head,
.diagnostics-summary {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
}
.diagnostics-head p,
.diagnostics-summary span,
.diagnostics-summary small {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.diagnostics-summary {
  align-items: center;
  margin: 18px 0;
  padding: 13px;
  border: 1px solid var(--q-border);
  border-radius: 7px;
  background: var(--q-bg-surface-soft);
}
.diagnostics-summary small {
  margin-left: auto;
}
.run-governance-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  margin: 16px 0;
  padding: 16px;
  border: 1px solid var(--q-border);
  border-radius: 7px;
  background: var(--q-bg-surface-soft);
}
.run-governance-card h3,
.run-governance-card p {
  margin: 0 0 6px;
}
.run-governance-card small {
  color: var(--q-text-secondary);
}
.runtime-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
}
.runtime-item {
  padding: 13px;
  border: 1px solid var(--q-border);
  border-radius: 7px;
  background: var(--q-bg-surface-soft);
}
.runtime-item > div {
  display: flex;
  justify-content: space-between;
  gap: 10px;
}
.runtime-item strong,
.runtime-item small,
.runtime-item p {
  display: block;
}
.runtime-item strong {
  color: var(--q-text-primary);
  font-size: 12px;
}
.runtime-item small,
.runtime-item p {
  margin: 6px 0 0;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
  line-height: 1.5;
}
.worker-table {
  margin-top: 18px;
  overflow: auto;
}
.worker-table h3 {
  margin-bottom: 11px;
}
@media (max-width: 1050px) {
  .settings-page {
    grid-template-columns: 170px minmax(0, 1fr);
  }
  .settings-content {
    padding: 20px;
  }
}
@media (max-width: 760px) {
  .settings-page {
    display: block;
    padding: 12px;
  }

  .settings-nav {
    max-height: none;
    margin-bottom: 12px;
  }

  .settings-content {
    padding: 8px 0 20px;
  }

  .system-settings :deep(.ant-form-item-row) {
    display: block;
  }
  .system-settings :deep(.ant-form-item-label) {
    padding-bottom: 5px;
  }
  .system-settings > .ant-btn {
    margin-left: 0;
  }
}
@media (max-width: 760px) {
  .system-settings {
    max-width: none;
  }
  .system-settings :deep(.ant-form-item) {
    display: block;
  }
  .system-settings :deep(.ant-form-item-label) {
    padding-bottom: 5px;
  }
  .system-settings > .ant-btn {
    margin-left: 0;
  }
}
.system-settings {
  max-width: none;
}
.system-settings .diagnostics-head {
  align-items: center;
  margin-bottom: 22px;
  padding-bottom: 18px;
  border-bottom: 1px solid var(--q-border);
}
.system-settings .diagnostics-head > div {
  min-width: 0;
}
.system-settings .diagnostics-head h3 {
  margin-bottom: 0;
}
.system-settings .diagnostics-head p {
  margin: 6px 0 0;
}
.system-settings .diagnostics-head .ant-btn {
  flex: none;
}
</style>
