<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ApiOutlined, CloudServerOutlined, ReloadOutlined, SearchOutlined, SettingOutlined } from '@ant-design/icons-vue'
import AppLayout from '@/layouts/AppLayout.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useMcpStore } from '@/stores/mcp'
import { createMcpServer, disableMcpServer, updateMcpServer } from '@/services/mcp.service'
import { isApiMode } from '@/api/client'
import type { McpServer, McpTool } from '@/types'
import { useProjectStore } from '@/stores/project'

const store = useMcpStore()
const projectStore = useProjectStore()
const search = ref('')
const activeNav = ref('MCP Server')
const selected = computed(() => store.selected)
const tools = computed(() => selected.value?.toolsList.filter((tool) => tool.name.includes(search.value)) ?? [])
const toolCount = computed(() => selected.value?.toolsList.length ?? 0)
const serverModalOpen = ref(false)
const editingServerId = ref<string | null>(null)
const serverForm = ref({ name: '', connectionType: 'Streamable HTTP', address: '', description: '' })
const loading = ref(false)
const errorMessage = ref('')
const actionMessage = ref('')
const serverMenuId = ref('')
const resources = computed(() => store.resources)
const healthyCount = computed(() => store.servers.filter((server) => server.status === '在线').length)
const successfulCalls = computed(() => store.calls.filter((call) => call.status === '成功').length)
const allToolsEnabled = computed(() => toolCount.value > 0 && tools.value.every((tool) => tool.enabled))
const toolPolicyModalOpen = ref(false)
const editingTool = ref<McpTool | null>(null)
const toolPolicyForm = ref({
  risk_level: 'low',
  side_effect: 'read',
  idempotent: true,
  requires_confirmation: false,
  workflow_compatible: false,
})
onMounted(async () => {
  if (!projectStore.loaded) await projectStore.loadProjects()
  await refresh()
})
const refresh = async (): Promise<void> => {
  loading.value = true
  errorMessage.value = ''
  try {
    await store.refresh(projectStore.currentProject?.id)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : 'MCP 数据加载失败'
  } finally {
    loading.value = false
  }
}
watch(
  () => projectStore.currentProject?.id,
  (projectId, previousProjectId) => {
    if (projectId && projectId !== previousProjectId) void refresh()
  },
)
const selectServer = async (serverId: string): Promise<void> => {
  store.selectedId = serverId
  try {
    await store.loadResources()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : 'MCP 资源加载失败'
  }
}
const toggleTool = async (toolId: string, checked: boolean): Promise<void> => {
  try {
    await store.toggleTool(selected.value?.id ?? '', toolId, checked)
    actionMessage.value = checked ? '工具已提交审核/启用策略' : '工具已停用'
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : 'MCP 工具状态保存失败'
  }
}
const togglePermission = async (permissionId: string, checked: boolean): Promise<void> => {
  try {
    await store.togglePermission(permissionId, checked)
    actionMessage.value = '权限已保存到服务端'
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : 'MCP 权限保存失败'
  }
}
const toggleAllTools = async (checked: boolean): Promise<void> => {
  for (const tool of tools.value.filter((item) => item.enabled !== checked)) {
    await toggleTool(tool.id, checked)
    if (errorMessage.value) break
  }
}
const openToolPolicy = (tool: McpTool): void => {
  editingTool.value = tool
  toolPolicyForm.value = {
    risk_level: tool.risk === '高' ? 'high' : tool.risk === '中' ? 'medium' : 'low',
    side_effect: tool.sideEffect ?? 'read',
    idempotent: tool.idempotent ?? true,
    requires_confirmation: tool.requiresConfirmation ?? tool.risk === '高',
    workflow_compatible: tool.workflowCompatible ?? false,
  }
  toolPolicyModalOpen.value = true
}
const saveToolPolicy = async (): Promise<void> => {
  if (!editingTool.value || !selected.value) return
  try {
    await store.updateToolPolicy(selected.value.id, editingTool.value.id, toolPolicyForm.value)
    actionMessage.value = '工具策略已保存到服务端'
    toolPolicyModalOpen.value = false
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '工具策略保存失败'
  }
}
const testConnection = async (): Promise<void> => {
  actionMessage.value = '连接测试中...'
  try {
    const result = await store.testSelected()
    actionMessage.value = result.status === 'healthy' || result.status === 'online' ? '连接测试通过' : `连接测试结果：${result.status}`
  } catch (error) {
    actionMessage.value = error instanceof Error ? error.message : '连接测试失败'
  }
}
const syncCapabilities = async (): Promise<void> => {
  actionMessage.value = '正在同步 MCP 能力...'
  try {
    await store.syncSelected()
    actionMessage.value = '能力同步完成'
  } catch (error) {
    actionMessage.value = error instanceof Error ? error.message : '能力同步失败'
  }
}
const disableServer = async (serverId: string): Promise<void> => {
  serverMenuId.value = ''
  try {
    await disableMcpServer(serverId)
    await refresh()
    actionMessage.value = 'MCP Server 已停用'
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : 'MCP Server 停用失败'
  }
}
const showServerTools = async (serverId: string): Promise<void> => {
  await selectServer(serverId)
  serverMenuId.value = ''
  activeNav.value = 'Tools'
}
const refreshServerCapabilities = async (): Promise<void> => {
  await syncCapabilities()
  serverMenuId.value = ''
}
const openServerModal = (server?: McpServer): void => {
  editingServerId.value = server?.id ?? null
  serverForm.value = {
    name: server?.name ?? '',
    connectionType: server?.connectionType ?? 'Streamable HTTP',
    address: server?.address?.startsWith('stdio://') ? '' : (server?.address ?? ''),
    description: server?.description ?? '',
  }
  serverModalOpen.value = true
  serverMenuId.value = ''
}
const saveServer = async (): Promise<void> => {
  if (!serverForm.value.name.trim()) {
    errorMessage.value = '请输入 MCP Server 名称'
    return
  }
  if (!editingServerId.value && !serverForm.value.address.trim()) {
    errorMessage.value = '请输入 MCP Server 地址'
    return
  }
  if (editingServerId.value) {
    try {
      const server = await updateMcpServer(editingServerId.value, {
        name: serverForm.value.name.trim(),
        description: serverForm.value.description.trim(),
        address: serverForm.value.address.trim() || undefined,
      })
      const index = store.servers.findIndex((item) => item.id === server.id)
      if (index >= 0) store.servers.splice(index, 1, server)
      store.selectedId = server.id
      await store.loadResources()
      actionMessage.value = 'MCP Server 信息已保存'
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : 'MCP Server 编辑失败'
      return
    }
  } else {
    try {
      const server: McpServer = await createMcpServer({
        ...serverForm.value,
        description: serverForm.value.description || '新建 MCP Server。',
      })
      store.addServer(server)
      actionMessage.value = 'MCP Server 草稿已创建'
    } catch (error) {
      errorMessage.value = error instanceof Error ? error.message : 'MCP Server 创建失败'
      return
    }
  }
  editingServerId.value = null
  serverForm.value = { name: '', connectionType: 'Streamable HTTP', address: '', description: '' }
  serverModalOpen.value = false
}
</script>

<template>
  <AppLayout>
    <div class="mcp-page" :class="{ 'mcp-single-panel': activeNav !== 'MCP Server' }">
      <aside class="mcp-sidebar panel">
        <h2>MCP 管理</h2>
        <button class="sidebar-add-button" type="button" @click="openServerModal()">＋ 添加服务器</button
        ><button
          v-for="item in ['MCP Server', 'Tools', 'Resources', 'Prompts', '权限', '调用记录', '状态监控']"
          :key="item"
          type="button"
          :class="{ active: activeNav === item }"
          @click="activeNav = item"
        >
          <CloudServerOutlined v-if="item === 'MCP Server'" /><ApiOutlined v-else />{{ item }}
        </button>
      </aside>
      <section class="server-list panel">
        <PageHeader
          eyebrow="TOOL CONNECTORS / 06"
          :title="activeNav === 'MCP Server' ? 'MCP Server 列表' : activeNav"
          description="管理可供 QCopilot 调用的外部工具、资源与提示。"
          ><a-button type="primary" @click="openServerModal()">＋ 添加服务器</a-button
          ><a-button :loading="loading" @click="refresh"><ReloadOutlined /></a-button
        ></PageHeader>
        <p v-if="errorMessage" class="error-message">{{ errorMessage }}</p>
        <p v-if="actionMessage" class="action-message">{{ actionMessage }}</p>
        <template v-if="activeNav === 'MCP Server'"
          ><div v-if="!loading && store.servers.length === 0" class="empty-state">服务端暂无已注册的 MCP Server。</div>
          <div
            v-for="server in store.servers"
            :key="server.id"
            role="button"
            tabindex="0"
            class="server-card"
            :class="{ selected: selected?.id === server.id }"
            @click="selectServer(server.id)"
            @keydown.enter="selectServer(server.id)"
          >
            <span class="server-icon">{{ server.icon }}</span>
            <div>
              <h3>{{ server.name }}</h3>
              <StatusTag :value="server.status" /><span class="server-count">工具 {{ server.tools }}　|　资源 {{ server.resources }}</span>
            </div>
            <span class="server-menu-wrap"
              ><button
                type="button"
                class="server-menu-button"
                aria-label="服务器操作"
                @click.stop="serverMenuId = serverMenuId === server.id ? '' : server.id"
              >
                ⋮</button
              ><span v-if="serverMenuId === server.id" class="server-menu"
                ><button type="button" @click.stop="showServerTools(server.id)">查看工具</button
                ><button type="button" @click.stop="openServerModal(server)">编辑服务器</button
                ><button type="button" @click.stop="refreshServerCapabilities">刷新能力</button
                ><button type="button" @click.stop="disableServer(server.id)">停用服务器</button></span
              ></span
            >
          </div></template
        ><template v-else-if="activeNav === 'Tools'"
          ><div class="sub-list-head">
            <span
              >全部工具 <small>共 {{ tools.length }} 个</small></span
            ><a-input v-model:value="search" placeholder="搜索工具名称" size="small"
              ><template #prefix><SearchOutlined /></template
            ></a-input>
          </div>
          <div v-if="!tools.length" class="empty-state">当前 Server 尚未发现匹配工具。</div>
          <div v-for="tool in tools" :key="tool.id" class="tool-list-item">
            <code>{{ tool.name }}</code
            ><span>{{ tool.description }}</span
            ><StatusTag :value="tool.risk === '高' ? '危险操作' : tool.type" /><a-button size="small" @click="openToolPolicy(tool)"
              >编辑策略</a-button
            ><a-switch size="small" :checked="tool.enabled" @change="toggleTool(tool.id, $event)" /></div></template
        ><template v-else-if="activeNav === 'Resources'"
          ><div v-if="!resources.length" class="empty-state">当前 Server 尚未发现可用资源。</div>
          <div v-for="resource in resources" :key="resource.id" class="resource-item">
            <span>◈</span>
            <div>
              <strong>{{ resource.uri }}</strong
              ><small
                >{{ resource.description || resource.name }}<template v-if="resource.mimeType"> · {{ resource.mimeType }}</template></small
              >
            </div>
            <a-switch size="small" :checked="resource.enabled" @change="store.toggleResource(resource.id, $event)" /></div></template
        ><template v-else-if="activeNav === 'Prompts'"
          ><div class="empty-state">当前 MCP 服务端未提供 Prompt 目录接口或 Prompt 记录。</div></template
        ><template v-else-if="activeNav === '权限'"
          ><div v-if="!store.permissions.length" class="empty-state">服务端未返回可编辑的 MCP 权限策略。</div>
          <table v-else class="mini-table">
            <thead>
              <tr>
                <th>主体</th>
                <th>范围</th>
                <th>动作</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="permission in store.permissions" :key="permission.id">
                <td>
                  {{ permission.subject }} <small>{{ permission.subjectType }}</small>
                </td>
                <td>{{ permission.scope }}</td>
                <td>{{ permission.actions.join('、') }}</td>
                <td><a-switch size="small" :checked="permission.enabled" @change="togglePermission(permission.id, $event)" /></td>
              </tr>
            </tbody></table></template
        ><template v-else-if="activeNav === '调用记录'"
          ><div v-if="!store.calls.length" class="empty-state">服务端暂无 MCP 审计调用记录。</div>
          <table v-else class="mini-table">
            <thead>
              <tr>
                <th>工具</th>
                <th>调用者</th>
                <th>状态</th>
                <th>时间</th>
                <th>耗时</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="call in store.calls" :key="call.id">
                <td>
                  <code>{{ call.tool }}</code>
                </td>
                <td>{{ call.caller }}</td>
                <td><StatusTag :value="call.status" /></td>
                <td>{{ call.calledAt }}</td>
                <td>{{ call.duration }}</td>
              </tr>
            </tbody>
          </table></template
        ><template v-else
          ><div class="monitor-card">
            <strong>服务健康度</strong>
            <div class="health-ring">{{ healthyCount }}/{{ store.servers.length || 0 }}</div>
            <p>
              在线 Server {{ healthyCount }} 个；审计记录成功 {{ successfulCalls }} / {{ store.calls.length }} 条。统计来自当前服务端返回。
            </p>
            <a-button type="primary" :loading="loading" @click="refresh">刷新监控</a-button>
          </div></template
        >
      </section>
      <section v-if="activeNav === 'MCP Server'" class="mcp-detail">
        <PageHeader eyebrow="SERVER DETAIL" :title="selected?.name ?? 'MCP Server'" description="查看连接信息、可用工具与权限状态。"
          ><a-button type="primary" :disabled="!selected" @click="testConnection"><ApiOutlined />测试连接</a-button
          ><a-button @click="activeNav = '权限'"><SettingOutlined />权限配置</a-button
          ><a-button :disabled="!selected" @click="syncCapabilities">同步能力</a-button></PageHeader
        >
        <div class="server-info panel">
          <h3>服务器信息</h3>
          <div class="info-grid">
            <div>
              <span>连接类型</span><strong>{{ selected?.connectionType ?? '—' }}</strong>
            </div>
            <div>
              <span>服务器地址</span><strong>{{ selected?.address ?? '—' }}</strong>
            </div>
            <div>
              <span>认证方式</span><strong>{{ selected?.authType ?? '—' }}</strong>
            </div>
            <div><span>认证状态</span><StatusTag :value="selected?.status ?? '离线'" /></div>
            <div>
              <span>描述信息</span><strong>{{ selected?.description ?? '—' }}</strong>
            </div>
            <div>
              <span>最后同步</span><strong>{{ selected?.updatedAt ?? '—' }}</strong>
            </div>
          </div>
        </div>
        <div class="tools-panel panel">
          <div class="tools-heading">
            <h3>可用工具（{{ selected?.tools ?? 0 }}）</h3>
            <span
              >已显示 {{ toolCount }} 个　<a-switch size="small" :checked="allToolsEnabled" :disabled="!toolCount" @change="toggleAllTools"
            /></span>
          </div>
          <a-input v-model:value="search" placeholder="搜索工具名称..." class="tool-search"
            ><template #prefix><SearchOutlined /></template
          ></a-input>
          <table>
            <thead>
              <tr>
                <th>工具名称</th>
                <th>描述</th>
                <th>类型</th>
                <th>风险级别</th>
                <th>启用状态</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="tool in tools" :key="tool.id">
                <td>
                  <code>{{ tool.name }}</code>
                </td>
                <td>{{ tool.description }}</td>
                <td>{{ tool.type }}</td>
                <td>
                  <span class="risk" :class="tool.risk === '高' ? 'high' : tool.risk === '中' ? 'middle' : ''">{{ tool.risk }}</span>
                </td>
                <td><a-switch size="small" :checked="tool.enabled" @change="toggleTool(tool.id, $event)" /></td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <a-modal
        v-model:open="serverModalOpen"
        :title="editingServerId ? '编辑 MCP Server' : '添加 MCP Server'"
        :ok-text="editingServerId ? '保存修改' : '保存服务器'"
        cancel-text="取消"
        @ok="saveServer"
        ><a-form layout="vertical"
          ><a-form-item label="服务器名称"><a-input v-model:value="serverForm.name" placeholder="例如：Geology Tools MCP" /></a-form-item
          ><a-form-item v-if="!editingServerId" label="连接类型"
            ><a-select
              v-model:value="serverForm.connectionType"
              :options="
                (isApiMode() ? ['Streamable HTTP'] : ['Streamable HTTP', 'SSE', 'stdio']).map((value) => ({ label: value, value }))
              " /></a-form-item
          ><a-form-item v-if="!editingServerId || serverForm.address" label="服务器地址"
            ><a-input
              v-model:value="serverForm.address"
              :disabled="Boolean(editingServerId && serverForm.connectionType === 'stdio')"
              placeholder="http://host:8000/mcp" /></a-form-item
          ><a-form-item label="描述"><a-textarea v-model:value="serverForm.description" :rows="3" /></a-form-item></a-form
      ></a-modal>
      <a-modal v-model:open="toolPolicyModalOpen" title="编辑 MCP 工具策略" ok-text="保存策略" cancel-text="取消" @ok="saveToolPolicy"
        ><a-form layout="vertical"
          ><a-form-item label="工具"><a-input :value="editingTool?.name" disabled /></a-form-item
          ><a-form-item label="风险级别"
            ><a-select
              v-model:value="toolPolicyForm.risk_level"
              :options="[
                { label: '低风险', value: 'low' },
                { label: '中风险', value: 'medium' },
                { label: '高风险', value: 'high' },
              ]" /></a-form-item
          ><a-form-item label="副作用类型"
            ><a-select
              v-model:value="toolPolicyForm.side_effect"
              :options="[
                { label: '只读查询', value: 'read' },
                { label: '分析计算', value: 'analysis' },
                { label: '写入/外部副作用', value: 'write' },
              ]" /></a-form-item
          ><a-form-item label="幂等执行"><a-switch v-model:checked="toolPolicyForm.idempotent" /></a-form-item
          ><a-form-item label="需要人工确认"><a-switch v-model:checked="toolPolicyForm.requires_confirmation" /></a-form-item
          ><a-form-item label="允许工作流调用"><a-switch v-model:checked="toolPolicyForm.workflow_compatible" /></a-form-item></a-form
      ></a-modal>
    </div>
  </AppLayout>
</template>

<style scoped lang="scss">
.mcp-page {
  display: grid;
  height: 100%;
  min-height: 0;
  grid-template-columns: minmax(184px, var(--q-sidebar-width)) 360px minmax(0, 1fr);
  gap: var(--q-space-4);
  padding: var(--q-space-4);
}
.mcp-sidebar,
.server-list {
  min-height: 0;
  overflow: auto;
  padding: var(--q-space-5) var(--q-space-4);
  box-shadow: none;
}
.mcp-sidebar h2 {
  margin: 0 0 20px 7px;
  color: var(--q-text-primary);
  font-size: 20px;
}
.mcp-sidebar button {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 10px;
  padding: 12px 10px;
  border: 0;
  border-radius: 6px;
  color: var(--q-text-secondary);
  background: transparent;
  text-align: left;
  cursor: pointer;
}
.mcp-sidebar button.active,
.mcp-sidebar button:hover {
  color: var(--q-sidebar-item-active-text);
  background: var(--q-sidebar-item-active);
}
.server-list :deep(.page-header) {
  align-items: flex-start;
  margin-bottom: 15px;
}
.server-list :deep(.page-header h1) {
  font-size: 17px;
}
.server-list :deep(.page-header p) {
  display: none;
}
.server-card {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 12px;
  margin-bottom: 9px;
  padding: 13px;
  border: 1px solid var(--q-border);
  border-radius: 8px;
  color: inherit;
  background: var(--q-bg-surface-raised);
  text-align: left;
  cursor: pointer;
}
.server-card:hover,
.server-card.selected {
  border-color: var(--q-card-selected-border);
  background: var(--q-card-selected-bg);
}
.server-icon {
  display: grid;
  width: 42px;
  height: 42px;
  place-items: center;
  border-radius: 9px;
  color: var(--q-text-body);
  background: var(--q-info-bg);
  font-size: 20px;
  font-weight: 700;
}
.server-card div {
  min-width: 0;
  flex: 1;
}
.server-card h3 {
  margin: 0 0 7px;
  color: var(--q-text-primary);
  font-size: 13px;
}
.server-card h3 small {
  padding: 2px 5px;
  border-radius: 3px;
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: var(--q-meta-size);
}
.server-count {
  margin-left: 10px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.server-card > b {
  color: var(--q-text-secondary);
  font-size: 19px;
}
.server-menu-wrap {
  position: relative;
  align-self: stretch;
}
.server-menu-button {
  padding: 0 4px;
  border: 0;
  color: var(--q-text-secondary);
  background: transparent;
  font-size: 19px;
  cursor: pointer;
}
.server-menu {
  position: absolute;
  top: 24px;
  right: 0;
  z-index: 5;
  width: 110px;
  padding: 4px;
  border: 1px solid var(--q-border);
  border-radius: 6px;
  background: var(--q-popover-bg);
  box-shadow: var(--q-shadow-md);
}
.server-menu button {
  display: block;
  width: 100%;
  padding: 7px;
  border: 0;
  color: var(--q-text-primary);
  background: transparent;
  font-size: var(--q-meta-size);
  text-align: left;
  cursor: pointer;
}
.server-menu button:hover {
  background: var(--q-sidebar-item-active);
}
.mcp-detail {
  min-width: 0;
  overflow: auto;
  padding: var(--q-space-5) var(--q-space-2) 24px;
}
.mcp-detail > :deep(.page-header) {
  margin-bottom: 12px;
}
.mcp-detail > :deep(.page-header h1) {
  font-size: 20px;
}
.server-info,
.tools-panel {
  padding: var(--q-space-4);
  box-shadow: none;
}
.server-info h3,
.tools-heading h3 {
  margin: 0 0 15px;
  color: var(--q-text-primary);
  font-size: 14px;
}
.info-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 16px;
}
.info-grid div {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 6px;
}
.info-grid span {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.info-grid strong {
  overflow: hidden;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
  font-weight: 400;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tools-panel {
  margin-top: 12px;
}
.tools-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.tools-heading span {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.tool-search {
  width: 260px;
  margin-bottom: 12px;
}
table {
  width: 100%;
  border-collapse: collapse;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
th,
td {
  padding: 13px 8px;
  border-bottom: 1px solid var(--q-border);
  text-align: left;
}
th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
  font-weight: 500;
}
code {
  color: var(--q-code-text);
}
.risk {
  padding: 3px 6px;
  border-radius: 3px;
  color: var(--q-success);
  background: var(--q-success-bg);
}
.risk.middle {
  color: var(--q-warning);
  background: var(--q-warning-bg);
}
.risk.high {
  color: var(--q-error);
  background: var(--q-error-bg);
}
.sub-list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 8px 0 15px;
  color: var(--q-text-primary);
}
.sub-list-head .ant-input {
  width: 180px;
}
.tool-list-item,
.resource-item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 13px 6px;
  border-bottom: 1px solid var(--q-border);
}
.tool-list-item span {
  flex: 1;
  color: var(--q-text-body);
  font-size: var(--q-meta-size);
}
.resource-item > span {
  color: var(--q-primary-hover);
  font-size: 18px;
}
.resource-item div {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 4px;
}
.resource-item strong {
  color: var(--q-text-body);
  font-size: 12px;
}
.resource-item small {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.mini-table {
  width: 100%;
  margin-top: 8px;
}
.mini-table td small {
  margin-left: 5px;
  color: var(--q-text-subtle);
  font-size: var(--q-meta-size);
}
.monitor-card {
  display: grid;
  place-items: center;
  min-height: 370px;
  padding: 30px;
  color: var(--q-text-body);
  text-align: center;
}
.health-ring {
  display: grid;
  width: 130px;
  height: 130px;
  margin: 25px;
  place-items: center;
  border: 14px solid var(--q-success);
  border-right-color: var(--q-primary);
  border-radius: 50%;
  color: var(--q-text-primary);
  font-size: 25px;
}
.monitor-card p {
  max-width: 300px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
  line-height: 1.7;
}
@media (max-width: 1280px) {
  .mcp-page {
    grid-template-columns: 165px 320px minmax(0, 1fr);
  }
  .info-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
@media (max-width: 1050px) {
  .mcp-page {
    grid-template-columns: 155px minmax(0, 1fr);
  }
  .server-list {
    display: none;
  }
}
.sidebar-add-button {
  margin-bottom: 12px;
  border: 1px dashed var(--q-border-strong) !important;
  color: var(--q-primary-hover) !important;
  background: var(--q-info-bg) !important;
}
.empty-state {
  display: grid;
  min-height: 180px;
  place-items: center;
  padding: 22px;
  color: var(--q-text-secondary);
  font-size: 12px;
  text-align: center;
}
.error-message {
  margin: 5px 0 10px;
  color: var(--q-error);
  font-size: var(--q-meta-size);
}
.action-message {
  margin: 5px 0 10px;
  color: var(--q-success);
  font-size: var(--q-meta-size);
}
.mcp-page.mcp-single-panel {
  grid-template-columns: 210px minmax(0, 1fr);
}
.mcp-page.mcp-single-panel .server-list {
  grid-column: 2;
}
.mcp-page.mcp-single-panel .sub-list-head small {
  margin-left: 6px;
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
  font-weight: 400;
}
.mcp-page.mcp-single-panel .tool-list-item {
  min-height: 58px;
}
.mcp-page.mcp-single-panel .tool-list-item code {
  min-width: 220px;
}
.mcp-page.mcp-single-panel .tool-list-item span {
  font-size: var(--q-meta-size);
}
.mcp-page.mcp-single-panel .tool-list-item .ant-btn {
  flex: none;
  padding: 0 7px;
  font-size: var(--q-meta-size);
}
@media (max-width: 1050px) {
  .mcp-page.mcp-single-panel {
    grid-template-columns: 155px minmax(0, 1fr);
  }
  .mcp-page.mcp-single-panel .server-list {
    display: block;
  }
}

/* Theme/layout normalization: use surfaces instead of hard-coded dark cards. */
.mcp-page {
  grid-template-columns: 176px 320px minmax(0, 1fr);
  gap: 16px;
  padding: 16px;
}
.mcp-sidebar,
.server-list,
.server-info,
.tools-panel,
.monitor-card {
  border: 1px solid var(--q-border);
  border-radius: var(--q-radius);
  background: var(--q-bg-surface);
}
.mcp-sidebar {
  display: flex;
  flex-direction: column;
}
.mcp-sidebar h2 {
  color: var(--q-text-primary);
}
.mcp-sidebar button {
  color: var(--q-text-secondary);
}
.mcp-sidebar button:hover {
  color: var(--q-text-primary);
  background: var(--q-sidebar-item-hover);
}
.mcp-sidebar button.active {
  color: var(--q-sidebar-item-active-text);
  background: var(--q-sidebar-item-active);
}
.sidebar-add-button {
  color: var(--q-primary-hover) !important;
  background: var(--q-info-bg) !important;
  border-color: var(--q-border-strong) !important;
}
.server-list {
  padding: 16px;
}
.server-card {
  background: var(--q-bg-surface-raised);
}
.server-card:hover,
.server-card.selected {
  border-color: var(--q-card-selected-border);
  background: var(--q-card-selected-bg);
}
.server-icon {
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
}
.server-card h3 {
  color: var(--q-text-primary);
}
.server-card h3 small {
  color: var(--q-primary-hover);
  background: var(--q-info-bg);
  font-size: var(--q-meta-size);
}
.server-count,
.server-menu-button {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.server-menu {
  background: var(--q-popover-bg);
  box-shadow: var(--q-shadow-md);
}
.server-menu button {
  color: var(--q-text-primary);
  font-size: var(--q-meta-size);
}
.server-menu button:hover {
  background: var(--q-control-hover);
}
.mcp-detail {
  padding: 16px 8px 24px;
}
.server-info h3,
.tools-heading h3,
.sub-list-head {
  color: var(--q-text-primary);
}
.info-grid span,
.tools-heading span {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.info-grid strong {
  color: var(--q-text-body);
  font-size: var(--q-body-size);
}
table {
  color: var(--q-text-body);
  font-size: var(--q-body-size);
}
th {
  color: var(--q-text-primary);
  background: var(--q-table-header-bg);
}
th,
td {
  border-bottom-color: var(--q-table-divider);
}
tbody tr:hover {
  background: var(--q-table-row-hover);
}
code {
  color: var(--q-code-text);
}
.risk {
  color: var(--q-success);
  background: var(--q-success-bg);
}
.risk.middle {
  color: var(--q-warning);
  background: var(--q-warning-bg);
}
.risk.high {
  color: var(--q-error);
  background: var(--q-error-bg);
}
.tool-list-item span,
.resource-item small,
.empty-state,
.mcp-page.mcp-single-panel .sub-list-head small {
  color: var(--q-text-secondary);
}
.resource-item strong,
.sub-list-head {
  color: var(--q-text-primary);
}
.resource-item > span {
  color: var(--q-primary-hover);
}
.monitor-card {
  color: var(--q-text-body);
}
.health-ring {
  color: var(--q-text-primary);
}
.monitor-card p {
  color: var(--q-text-secondary);
  font-size: var(--q-meta-size);
}
.error-message {
  color: var(--q-error);
  font-size: var(--q-meta-size);
}
.action-message {
  color: var(--q-success);
  font-size: var(--q-meta-size);
}
@media (max-width: 1280px) {
  .mcp-page {
    grid-template-columns: 176px 300px minmax(0, 1fr);
  }
}
@media (max-width: 1050px) {
  .mcp-page {
    grid-template-columns: 176px minmax(0, 1fr);
  }
  .mcp-page:not(.mcp-single-panel) .server-list {
    display: none;
  }
}
@media (max-width: 760px) {
  .mcp-page,
  .mcp-page.mcp-single-panel {
    display: block;
    padding: 12px;
  }
  .mcp-sidebar,
  .server-list {
    margin-bottom: 12px;
  }
  .mcp-detail {
    padding: 8px 0 20px;
  }
  .info-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 1280px) {
  .mcp-page {
    grid-template-columns: 200px 300px minmax(0, 1fr);
  }
}
@media (max-width: 1050px) {
  .mcp-page {
    grid-template-columns: 200px minmax(0, 1fr);
  }
}
</style>
