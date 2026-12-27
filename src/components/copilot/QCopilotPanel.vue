<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { RobotOutlined } from '@ant-design/icons-vue'
import { Modal, message } from 'ant-design-vue'
import ConversationHeader from '@/components/copilot/ConversationHeader.vue'
import ConversationHistoryPanel from '@/components/copilot/ConversationHistoryPanel.vue'
import MessageTimeline from '@/components/copilot/MessageTimeline.vue'
import ComposerContainer from '@/components/copilot/ComposerContainer.vue'
import CopilotErrorAlert from '@/components/copilot/CopilotErrorAlert.vue'
import { modeLabels, useCopilotStore } from '@/stores/copilot'
import { useLayerStore } from '@/stores/layer'
import { useProjectStore } from '@/stores/project'
import { useAuthStore } from '@/stores/auth'
import { setActiveProjectId } from '@/services/project-context'
import { ApiRequestError, isApiMode } from '@/api/client'
import { useWorkspaceLayoutStore } from '@/stores/workspaceLayout'
import { useWorkflowWorkbenchStore } from '@/stores/workflowWorkbench'
import { planWorkflow } from '@/services/workflow.service'
import type { WorkflowPlanPayload } from '@/types'

const copilotStore = useCopilotStore()
const props = defineProps<{ embedded?: boolean }>()
const router = useRouter()
const route = useRoute()
const projectStore = useProjectStore()
const authStore = useAuthStore()
const layerStore = useLayerStore()
const workspaceLayout = useWorkspaceLayoutStore()
const workflowWorkbench = useWorkflowWorkbenchStore()
const loadError = ref('')
const loadErrorDetail = ref('')
const addedLayerIds = computed(() => layerStore.aiLayers.filter((layer) => layer.visible).map((layer) => layer.id))

const setLoadError = (error: unknown, fallback: string): void => {
  const raw = error instanceof Error ? error.message : fallback
  loadErrorDetail.value = raw !== fallback ? raw : ''
  if (error instanceof ApiRequestError) {
    if (error.status === 401) loadError.value = '登录状态已失效，请重新登录。'
    else if (error.status === 404) loadError.value = '当前服务版本不一致，已尝试兼容加载；请刷新后重试。'
    else if (error.status === 429) loadError.value = '请求过于频繁，请稍后再试。'
    else if (error.status && error.status >= 500) loadError.value = '服务暂时不可用，请稍后重试。'
    else loadError.value = error.message || fallback
    return
  }
  if (/Network Error|无法连接|fetch failed/iu.test(raw)) loadError.value = '无法连接服务，请确认后端正在运行。'
  else loadError.value = raw || fallback
}

const clearLoadError = (): void => {
  loadError.value = ''
  loadErrorDetail.value = ''
}

const focusWorkflowPanel = (): void => {
  const mapArea = document.querySelector<HTMLElement>('.workspace-map-area')
  const rect = mapArea?.getBoundingClientRect()
  const availableWidth = rect?.width ?? window.innerWidth
  const availableHeight = rect?.height ?? window.innerHeight
  const width = Math.min(820, Math.max(420, Math.round(availableWidth * 0.58)))
  const height = Math.min(650, Math.max(360, Math.round(availableHeight * 0.72)))
  workspaceLayout.setPanel({
    id: 'workflow',
    x: Math.max(12, Math.round((availableWidth - width) / 2)),
    y: Math.max(12, Math.round((availableHeight - height) / 2)),
    width,
    height,
    mode: 'normal',
    docked: false,
    dockZone: 'float',
  })
}

const suggestions = [
  '查询胶东地区成矿概率大于0.6的区域',
  '什么是斑岩型铜矿？',
  '分析成矿带中大于0.6的区域有哪些？',
  '对断层和2km缓冲区进行空间分析',
]

const send = async (message: string): Promise<void> => {
  await copilotStore.sendMessage(message)
  await copilotStore.loadConversations()
}
const retryWorkflow = async (): Promise<void> => {
  const message = copilotStore.currentTask?.userMessage?.trim()
  if (!message) return
  copilotStore.setMode('workflow')
  await copilotStore.sendMessage(message)
  await copilotStore.loadConversations()
}
const stop = (): void => {
  copilotStore.stopMessage()
}
const addLayer = async (layerId: string): Promise<void> => {
  const sourceLayer = layerStore.layers.find((layer) => layer.id === layerId)
  if (sourceLayer) layerStore.addLayer(sourceLayer)
  else if (isApiMode()) {
    await layerStore.load(projectStore.currentProject?.id)
  } else
    layerStore.addLayer({
      id: layerId,
      name: '演示结果图层',
      category: 'AI生成结果',
      type: 'result',
      visible: true,
      color: '#a855f7',
      isAi: true,
      featureKey: 'prediction',
    })
}
const handleSuggestion = (suggestion: string): void => {
  void send(suggestion)
}
const openWorkflowWorkbench = async (payload: WorkflowPlanPayload): Promise<void> => {
  const projectId = projectStore.currentProject?.id ?? copilotStore.projectId
  if (!projectId) return
  try {
    await workflowWorkbench.openPlan(payload, projectId, copilotStore.conversationId ?? undefined, copilotStore.currentTask?.id)
    workspaceLayout.open('workflow')
    focusWorkflowPanel()
  } catch (error) {
    setLoadError(error, '工作流计划加载失败')
  }
}
const executeWorkflowFromAssistant = async (payload: WorkflowPlanPayload): Promise<void> => {
  const projectId = projectStore.currentProject?.id ?? copilotStore.projectId
  if (!projectId || payload.definitionStatus !== 'ready') return
  try {
    await workflowWorkbench.openPlan(payload, projectId, copilotStore.conversationId ?? undefined, copilotStore.currentTask?.id)
    await workflowWorkbench.execute(true)
    workspaceLayout.open('workflow')
    focusWorkflowPanel()
  } catch (error) {
    setLoadError(error, '工作流执行失败')
  }
}
const viewWorkflow = (payload: WorkflowPlanPayload): void => {
  void openWorkflowWorkbench(payload)
}
const editWorkflow = (payload: WorkflowPlanPayload): void => {
  void openWorkflowWorkbench(payload)
}
const selectWorkflowCandidate = async (payload: WorkflowPlanPayload, workflowId: string): Promise<void> => {
  const projectId = projectStore.currentProject?.id ?? copilotStore.projectId
  if (!projectId) return
  try {
    const selectedLayers = layerStore.layers
      .filter((layer) => layer.visible)
      .map((layer) => ({
        id: layer.id,
        project_id: projectId,
        name: layer.name,
        layer_type: layer.type === 'raster' ? 'raster' : 'vector',
        geometry_type: layer.geometryType,
        crs: layer.sourceCrs,
        feature_count: layer.featureTotal,
        metadata: {
          feature_endpoint: layer.featureEndpoint,
          raster_endpoint: layer.rasterEndpoint,
          feature_key: layer.featureKey,
          style_key: layer.styleKey,
        },
      }))
    const result = await planWorkflow(
      payload.planningGoal ?? payload.title,
      projectId,
      selectedLayers,
      copilotStore.conversationId ?? payload.conversationId,
      workflowId,
    )
    const definition = result.workflow ?? undefined
    const nodes = Array.isArray(definition?.nodes) ? definition.nodes : []
    const validationErrors =
      result.validation?.issues?.map((issue) => ({
        code: issue.code,
        message: issue.message,
        nodeId: issue.node_id,
      })) ?? []
    const candidates = (result.candidates ?? []).map((candidate) => ({
      workflowId: String(candidate.workflow_id ?? ''),
      version: Number(candidate.version ?? 1),
      name: String(candidate.name ?? ''),
      score: Number(candidate.score ?? 0),
      reasons: Array.isArray(candidate.reasons) ? candidate.reasons.map(String) : [],
      usable: Boolean(candidate.usable),
      coveredOperations: Array.isArray(candidate.covered_operations) ? candidate.covered_operations.map(String) : undefined,
      missingOperations: Array.isArray(candidate.missing_operations) ? candidate.missing_operations.map(String) : undefined,
      coverageScore: candidate.coverage_score ? Number(candidate.coverage_score) : undefined,
    }))
    const updated: WorkflowPlanPayload = {
      ...payload,
      title: definition?.name ?? payload.title,
      summary: definition?.description ?? payload.summary,
      planningGoal: payload.planningGoal ?? payload.title,
      planningStatus: result.status,
      planningSource: result.source,
      sourceWorkflowId: result.reused_workflow_id ?? undefined,
      sourceWorkflowVersion: result.reused_workflow_version ?? undefined,
      planningMessage: result.message,
      planningAuditId: result.planning_audit_id ?? undefined,
      repairAttempts: result.repair_attempts,
      missingInputs: result.missing_inputs,
      candidateWorkflows: candidates,
      definition: definition ? (definition as unknown as Record<string, unknown>) : undefined,
      workflowId: definition?.workflow_id,
      projectId,
      definitionStatus: nodes.length ? (result.validation?.valid === false ? 'invalid' : 'ready') : 'pending',
      canOpenWorkbench: nodes.length > 0,
      validationStatus: result.validation ? (result.validation.valid ? 'valid' : 'invalid') : 'pending',
      validationErrors,
      steps: nodes.map((node, index) => {
        const item = node as Record<string, unknown>
        return {
          index: index + 1,
          label: String(item.label ?? item.tool_name ?? `节点 ${index + 1}`),
          detail: String(item.description ?? item.tool_name ?? ''),
        }
      }),
      estimatedTime: `约 ${Math.max(1, nodes.length * 2)} 分钟`,
    }
    Object.assign(payload, updated)
    if (definition) {
      await workflowWorkbench.openPlan(updated, projectId, copilotStore.conversationId ?? undefined, copilotStore.currentTask?.id)
      workspaceLayout.open('workflow')
      focusWorkflowPanel()
    }
  } catch (error) {
    setLoadError(error, '工作流候选选择失败')
  }
}
const viewSources = (): void => {
  void router.push('/knowledge')
}
const welcome = computed(
  () =>
    `您好，${authStore.user?.name ?? '用户'}\n\n我是 QCopilot 地矿智能体助手，可以协助您进行地质数据分析、知识检索、工作流规划和报告生成。\n\n当前模式：${modeLabels[copilotStore.mode]}`,
)

const historyOpen = ref(false)
const historyQuery = ref('')
const historyIncludeArchived = ref(false)
let initializing = false
const activeConversationTitle = computed(() => {
  const active = copilotStore.conversations.find((item) => item.id === copilotStore.conversationId)
  if (active?.title) return active.title
  const latestUserMessage = [...copilotStore.messages].reverse().find((item) => item.role === 'user' && item.content?.trim())
  if (latestUserMessage?.content) {
    const title = latestUserMessage.content.trim().replace(/\s+/gu, ' ')
    return title.length > 30 ? `${title.slice(0, 30)}…` : title
  }
  return '新会话'
})

const startNewConversation = (): void => {
  copilotStore.startNewConversation()
  historyOpen.value = false
  copilotStore.messages.push({
    id: `welcome_${Date.now()}`,
    role: 'assistant',
    type: 'text',
    content: welcome.value,
    createdAt: new Date().toISOString(),
  })
}

const clearCurrentMessages = (): void => {
  Modal.confirm({
    title: '清空当前消息',
    content: '这会清除当前页面中的消息记录。',
    okText: '清空',
    cancelText: '取消',
    okButtonProps: { danger: true },
    onOk: () => copilotStore.clearMessages(),
  })
}

const toggleHistory = async (): Promise<void> => {
  historyOpen.value = !historyOpen.value
  if (historyOpen.value) await copilotStore.loadConversations(undefined, historyIncludeArchived.value, historyQuery.value)
}

const setHistoryScope = async (includeArchived: boolean, query: string): Promise<void> => {
  historyIncludeArchived.value = includeArchived
  historyQuery.value = query
  await copilotStore.loadConversations(undefined, historyIncludeArchived.value, query)
}

const selectConversation = async (conversationId: string): Promise<void> => {
  try {
    await copilotStore.selectConversation(conversationId, true)
    historyOpen.value = false
  } catch (error) {
    setLoadError(error, '会话切换失败')
  }
}

const renameConversation = async (conversationId: string, title: string): Promise<void> => {
  try {
    await copilotStore.renameConversation(conversationId, title)
  } catch (error) {
    setLoadError(error, '会话重命名失败')
  }
}

const archiveConversation = async (conversation: (typeof copilotStore.conversations)[number]): Promise<void> => {
  if (conversation.status === 'archived') {
    try {
      await copilotStore.restoreConversation(conversation.id)
    } catch (error) {
      setLoadError(error, '会话恢复失败')
    }
    return
  }
  Modal.confirm({
    title: '归档会话',
    content: `归档“${conversation.title}”后仍可在“已归档”中恢复，是否继续？`,
    okText: '归档',
    cancelText: '取消',
    onOk: async () => {
      try {
        await copilotStore.archiveConversation(conversation.id)
        if (copilotStore.conversationId === null && copilotStore.messages.length === 0) startNewConversation()
        message.success('会话已归档')
      } catch (error) {
        setLoadError(error, '会话归档失败')
        throw error
      }
    },
  })
}

const initialize = async (): Promise<void> => {
  if (initializing) return
  initializing = true
  loadError.value = ''
  loadErrorDetail.value = ''
  try {
    if (!projectStore.loaded) await projectStore.loadProjects()
    const projectId = String(route.params.projectId ?? projectStore.currentProject?.id ?? projectStore.projects[0]?.id ?? '')
    if (!projectId) throw new Error('missing_project_context：当前没有可用项目。')
    copilotStore.setProject(projectId)
    setActiveProjectId(projectId)
    await copilotStore.restoreSession(projectId)
    if (copilotStore.messages.length === 0)
      copilotStore.messages.push({
        id: 'welcome',
        role: 'assistant',
        type: 'text',
        content: welcome.value,
        createdAt: new Date().toISOString(),
      })
  } catch (error: unknown) {
    setLoadError(error, '项目和助手数据加载失败')
  } finally {
    initializing = false
  }
}

onMounted(() => {
  void initialize()
})

watch(
  () => String(route.params.projectId ?? projectStore.currentProject?.id ?? ''),
  (projectId, previousProjectId) => {
    if (projectId && projectId !== previousProjectId) void initialize()
  },
)
</script>

<template>
  <aside class="copilot-panel panel" :class="{ embedded: props.embedded }">
    <div class="copilot-header">
      <div class="copilot-title">
        <span class="copilot-logo"><RobotOutlined /></span><strong>QCopilot 助手</strong>
      </div>
    </div>

    <ConversationHeader
      :conversation-title="activeConversationTitle"
      :project-name="projectStore.currentProject?.name ?? '项目加载中…'"
      :mode="copilotStore.mode"
      :history-open="historyOpen"
      @history="void toggleHistory()"
      @new-conversation="startNewConversation"
      @clear-messages="clearCurrentMessages"
    />
    <ConversationHistoryPanel
      :open="historyOpen"
      :conversations="copilotStore.conversations"
      :active-conversation-id="copilotStore.conversationId"
      :loading="copilotStore.conversationsLoading"
      :error="copilotStore.conversationsError"
      :query="historyQuery"
      :include-archived="historyIncludeArchived"
      @close="historyOpen = false"
      @new-conversation="startNewConversation"
      @query-change="historyQuery = $event"
      @scope-change="setHistoryScope"
      @select="selectConversation($event.id)"
      @rename="renameConversation"
      @archive="archiveConversation"
    />
    <CopilotErrorAlert v-if="loadError" :message="loadError" :detail="loadErrorDetail" @retry="void initialize()" @clear="clearLoadError" />

    <MessageTimeline
      :messages="copilotStore.messages"
      :added-layer-ids="addedLayerIds"
      :is-sending="copilotStore.isSending"
      :suggestions="suggestions"
      @add-layer="addLayer"
      @confirm="copilotStore.confirmTask(true)"
      @edit-query="copilotStore.editQueryPlan"
      @cancel="copilotStore.confirmTask(false)"
      @execute-workflow="executeWorkflowFromAssistant"
      @view-workflow="viewWorkflow"
      @edit-workflow="editWorkflow"
      @select-workflow-candidate="selectWorkflowCandidate"
      @view-sources="viewSources"
      @retry-workflow="retryWorkflow"
      @suggestion="handleSuggestion"
    />

    <ComposerContainer :disabled="copilotStore.isSending" @send="send" @stop="stop" />
  </aside>
</template>

<style scoped lang="scss">
.copilot-panel {
  position: relative;
  display: flex;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
  padding: 12px;
  overflow: hidden;
  border-radius: var(--q-panel-radius, 10px);
  background: var(--q-bg-surface);
  box-shadow: none;
}
.copilot-panel.embedded {
  padding: 10px;
  border-radius: 0;
}
.copilot-panel.embedded .copilot-header {
  padding-top: 0;
}
.copilot-panel.embedded .copilot-title {
  display: none;
}
.copilot-header {
  display: flex;
  min-width: 0;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  min-height: 32px;
  padding: 0 2px 10px;
  border-bottom: 1px solid var(--q-border);
}
.copilot-title {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 8px;
}
.copilot-logo {
  display: grid;
  width: 27px;
  height: 27px;
  place-items: center;
  border-radius: 8px;
  color: var(--q-text-inverse);
  background: linear-gradient(135deg, #63d7f0, #3788ef);
  font-size: 16px;
}
.copilot-title strong {
  overflow: hidden;
  color: var(--q-text-primary);
  font-size: 16px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
@media (max-width: 420px) {
  .copilot-panel {
    padding: 8px;
  }
  .suggestions {
    margin-left: 26px;
  }
}
</style>
