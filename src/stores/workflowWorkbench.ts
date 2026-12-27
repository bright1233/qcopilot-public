import { defineStore } from 'pinia'
import type { Edge, Node } from '@vue-flow/core'
import {
  createWorkflowDraft,
  executeWorkflow,
  getWorkflowDetail,
  getWorkflowNodeLibrary,
  getWorkflowRun,
  getWorkflowRunEvents,
  saveWorkflow,
  updateWorkflowDraft,
  validateWorkflow,
  type WorkflowDefinitionPayload,
} from '@/services/workflow.service'
import type { WorkflowNodeData, WorkflowPlanPayload } from '@/types'
import { isApiMode } from '@/api/client'
import { useLayerStore } from '@/stores/layer'
import type { LayerItem } from '@/types'

const edgeStyle = (disabled = false): Edge['style'] => ({
  stroke: 'var(--q-primary-hover)',
  strokeWidth: 2,
  strokeDasharray: disabled ? '6 5' : undefined,
  opacity: disabled ? 0.42 : 1,
})

const layerDescriptor = (projectId: string, layer: LayerItem): Record<string, unknown> => ({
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
    source_ref: layer.sourceRef,
  },
})

const visibleLayerDescriptors = (projectId: string): unknown[] => {
  const layerStore = useLayerStore()
  return layerStore.layers.filter((layer) => layer.visible).map((layer) => layerDescriptor(projectId, layer))
}

const layerDescriptorsForNodes = (projectId: string, nodes: Array<Node<WorkflowNodeData>>): unknown[] => {
  const layerStore = useLayerStore()
  const descriptors = visibleLayerDescriptors(projectId)
  const existing = new Set(descriptors.map((item) => String((item as Record<string, unknown>).id ?? '')))
  for (const node of nodes) {
    const layerId = node.data?.dataRef?.layerId
    if (!layerId || existing.has(layerId)) continue
    const layer = layerStore.layers.find((item) => item.id === layerId)
    if (!layer) continue
    descriptors.push(layerDescriptor(projectId, layer))
    existing.add(layerId)
  }
  return descriptors
}

const normalizeNode = (item: Record<string, unknown>, index: number, library: WorkflowNodeData[]): Node<WorkflowNodeData> => {
  const tool = String(item.tool_name ?? item.tool ?? '')
  const contract = library.find((candidate) => candidate.tool === tool)
  return {
    id: String(item.id ?? `node-${index + 1}`),
    type: 'default',
    position: (item.position as { x: number; y: number }) ?? { x: 80 + index * 250, y: 130 },
    data: {
      ...contract,
      nodeType: item.node_type === 'subworkflow' ? 'subworkflow' : item.node_type === 'data' ? 'data' : 'tool',
      tool,
      toolVersion: String(item.tool_version ?? contract?.toolVersion ?? 'v1'),
      workflowId: item.workflow_id ? String(item.workflow_id) : undefined,
      workflowVersion: item.workflow_version ? Number(item.workflow_version) : undefined,
      label: String(item.label ?? contract?.label ?? `节点 ${index + 1}`),
      category: String(item.category ?? contract?.category ?? '空间分析'),
      params: (item.params as Record<string, unknown>) ?? contract?.params ?? {},
      inputs: (item.inputs as Record<string, unknown>) ?? {},
      disabled: Boolean((item.metadata as Record<string, unknown> | undefined)?.disabled),
      outputAliases: (item.output_aliases as Record<string, string>) ?? {},
      workflowInputPorts: (item.metadata as Record<string, unknown> | undefined)
        ?.workflow_input_ports as WorkflowNodeData['workflowInputPorts'],
      workflowOutputPortDefinitions: (item.metadata as Record<string, unknown> | undefined)
        ?.workflow_output_ports as WorkflowNodeData['workflowOutputPortDefinitions'],
      runtimeToolName: String((item.metadata as Record<string, unknown> | undefined)?.runtime_tool_name ?? contract?.runtimeToolName ?? ''),
      scenarioTags:
        ((item.metadata as Record<string, unknown> | undefined)?.scenario_tags as string[] | undefined) ?? contract?.scenarioTags ?? [],
      dataRef:
        (item.data_ref as WorkflowNodeData['dataRef']) ??
        ((item.metadata as Record<string, unknown> | undefined)?.data_ref as WorkflowNodeData['dataRef']) ??
        undefined,
      outputLayers: ((item.metadata as Record<string, unknown> | undefined)?.output_layers as WorkflowNodeData['outputLayers']) ?? {},
      metadata: (item.metadata as Record<string, unknown> | undefined) ?? {},
    },
  }
}

export const useWorkflowWorkbenchStore = defineStore('workflowWorkbench', {
  state: () => ({
    projectId: '',
    draftId: null as string | null,
    workflowId: null as string | null,
    planningAuditId: null as string | null,
    conversationId: null as string | null,
    version: 0,
    revision: 1,
    name: '新建工作流',
    description: '',
    inputs: [] as unknown[],
    outputs: [] as unknown[],
    workflowMetadata: {} as Record<string, unknown>,
    createdBy: 'workspace',
    sourceType: 'manual',
    selectedLayers: [] as unknown[],
    taskId: null as string | null,
    nodes: [] as Node<WorkflowNodeData>[],
    edges: [] as Edge[],
    nodeLibrary: [] as WorkflowNodeData[],
    selectedNodeId: null as string | null,
    dirty: false,
    loading: false,
    saving: false,
    validating: false,
    running: false,
    error: '',
    validationErrors: [] as Array<{ code?: string; message: string; nodeId?: string }>,
    validationRequiresConfirmation: false,
    runId: null as string | null,
    nodeStatuses: {} as Record<string, 'idle' | 'queued' | 'running' | 'success' | 'failed' | 'skipped' | 'waiting_user'>,
    baseline: '',
    draftSaving: false,
    lastSavedAt: null as string | null,
    runEventSequence: 0,
    runEventTimer: null as number | null,
    /** True when the assistant returned only a textual TaskPlan. */
    planOnly: false,
  }),
  getters: {
    canRun: (state): boolean => !state.planOnly && !state.running && state.nodes.length > 0 && state.validationErrors.length === 0,
  },
  actions: {
    snapshot(): string {
      return JSON.stringify({ name: this.name, nodes: this.nodes, edges: this.edges })
    },
    markClean(): void {
      this.baseline = this.snapshot()
      this.dirty = false
    },
    markDirty(): void {
      this.dirty = this.snapshot() !== this.baseline
    },
    setProjectContext(projectId: string): void {
      if (projectId) this.projectId = projectId
    },
    async loadLibrary(): Promise<void> {
      if (this.nodeLibrary.length) return
      this.nodeLibrary = await getWorkflowNodeLibrary()
    },
    async openWorkflow(workflowId: string, projectId: string): Promise<void> {
      this.loading = true
      this.error = ''
      try {
        await this.loadLibrary()
        const detail = await getWorkflowDetail(workflowId)
        if (detail.project_id !== projectId) throw new Error('工作流不属于当前项目，已阻止加载')
        this.projectId = projectId
        this.workflowId = workflowId
        this.planningAuditId = typeof detail.metadata?.planning_audit_id === 'string' ? detail.metadata.planning_audit_id : null
        this.version = detail.version
        this.revision = detail.version
        this.name = detail.name
        this.description = detail.description
        this.inputs = Array.isArray(detail.inputs) ? [...detail.inputs] : []
        this.outputs = Array.isArray(detail.outputs) ? [...detail.outputs] : []
        this.workflowMetadata = { ...(detail.metadata ?? {}) }
        this.createdBy = 'workspace'
        this.sourceType = 'manual'
        this.taskId = null
        const library = [...this.nodeLibrary] as WorkflowNodeData[]
        const rawNodes = detail.nodes as Array<Record<string, unknown>>
        const nextNodes: Array<Node<WorkflowNodeData>> = rawNodes.map((item, index) => normalizeNode(item, index, library))
        ;(this as unknown as { nodes: Node<WorkflowNodeData>[] }).nodes = nextNodes
        this.selectedLayers = layerDescriptorsForNodes(projectId, nextNodes)
        this.edges = (detail.edges as Array<Record<string, unknown>>).map((item, index) => {
          const disabled = Boolean((item.metadata as Record<string, unknown> | undefined)?.disabled)
          return {
            id: String(item.id ?? `edge-${index}`),
            source: String(item.source_node_id ?? ''),
            target: String(item.target_node_id ?? ''),
            sourceHandle: String(item.source_port ?? 'output'),
            targetHandle: String(item.target_port ?? 'input'),
            animated: !disabled,
            data: { disabled },
            style: edgeStyle(disabled),
          }
        })
        this.selectedNodeId = null
        this.planOnly = false
        this.markClean()
      } catch (error) {
        this.error = error instanceof Error ? error.message : '工作流加载失败'
        throw error
      } finally {
        this.loading = false
      }
    },
    async openPlan(payload: WorkflowPlanPayload, projectId: string, conversationId?: string, taskId?: string): Promise<void> {
      await this.loadLibrary()
      this.projectId = projectId
      // Do not invent a persisted draft id for a text-only plan.  A real id is
      // allocated only after a validated definition is sent to the backend.
      this.draftId = payload.draftId ?? null
      this.workflowId = payload.workflowId ?? null
      this.planningAuditId = payload.planningAuditId ?? null
      this.conversationId = conversationId ?? payload.conversationId ?? null
      this.taskId = taskId ?? payload.sourceTaskId ?? null
      this.version = payload.revision ?? 0
      this.revision = payload.revision ?? 1
      this.name = payload.title || 'AI生成工作流'
      this.description = payload.summary ?? ''
      const definition = payload.definition
      this.inputs = Array.isArray(definition?.inputs) ? [...(definition.inputs as unknown[])] : []
      this.outputs = Array.isArray(definition?.outputs) ? [...(definition.outputs as unknown[])] : []
      this.workflowMetadata = { ...((definition?.metadata as Record<string, unknown> | undefined) ?? {}) }
      this.createdBy = String(definition?.created_by ?? 'workspace')
      this.sourceType = String(definition?.source_type ?? 'ai_generated')
      const definitionNodes = Array.isArray(definition?.nodes) ? (definition.nodes as Array<Record<string, unknown>>) : []
      // A TaskPlan is descriptive only.  Never turn a step into a node by
      // position in the palette: that can silently execute an unrelated GIS
      // algorithm.  The workbench remains available for manual authoring, but
      // it is explicitly non-executable until a WorkflowDefinition exists.
      const nextNodes = definitionNodes.map((item, index) => normalizeNode(item, index, this.nodeLibrary))
      ;(this as unknown as { nodes: Node<WorkflowNodeData>[] }).nodes = nextNodes
      this.selectedLayers = layerDescriptorsForNodes(projectId, nextNodes)
      const rawEdges = Array.isArray(definition?.edges) ? (definition.edges as Array<Record<string, unknown>>) : []
      const planEdges: Edge[] = rawEdges.length
        ? rawEdges.map((item, index) => {
            const disabled = Boolean((item.metadata as Record<string, unknown> | undefined)?.disabled)
            return {
              id: String(item.id ?? `edge-${index}`),
              source: String(item.source_node_id ?? item.source ?? ''),
              target: String(item.target_node_id ?? item.target ?? ''),
              sourceHandle: String(item.source_port ?? item.sourceHandle ?? 'output'),
              targetHandle: String(item.target_port ?? item.targetHandle ?? 'input'),
              animated: !disabled,
              data: { disabled },
              style: edgeStyle(disabled),
            }
          })
        : []
      ;(this as unknown as { edges: Edge[] }).edges = planEdges
      this.selectedNodeId = null
      this.planOnly = definitionNodes.length === 0
      this.error = this.planOnly
        ? '当前仅返回文字任务计划，尚未生成可执行工作流。请先补充输入图层或在工作台手动编排。'
        : taskId
          ? ''
          : this.error
      this.validationErrors = this.planOnly
        ? [{ code: 'WORKFLOW_DEFINITION_PENDING', message: '尚未生成可执行的 WorkflowDefinition。' }]
        : (payload.validationErrors ?? [])
      this.markClean()
      if (isApiMode() && !this.planOnly) {
        try {
          const draft = await createWorkflowDraft(
            this.buildDefinition(),
            this.draftId,
            this.conversationId,
            taskId,
            payload.planningAuditId,
          )
          this.draftId = draft.draft_id
          this.revision = draft.revision
        } catch (error) {
          this.error = error instanceof Error ? error.message : '工作流草稿初始化失败'
        }
      }
    },
    setGraph(nodes: Node<WorkflowNodeData>[], edges: Edge[]): void {
      const store = this as unknown as { nodes: Node<WorkflowNodeData>[]; edges: Edge[] }
      store.nodes = nodes
      store.edges = edges
      if (nodes.length > 0 && this.planOnly) {
        this.planOnly = false
        this.validationErrors = []
        this.error = ''
      }
      this.markDirty()
    },
    setSelectedNode(nodeId: string | null): void {
      this.selectedNodeId = nodeId
    },
    buildDefinition(): WorkflowDefinitionPayload {
      const graph = this as unknown as { nodes: Node<WorkflowNodeData>[]; edges: Edge[] }
      const explicitOutputNodes = graph.nodes.filter((node) => node.data?.workflowOutputPorts !== undefined)
      const explicitOutputs = explicitOutputNodes.flatMap((node) => {
        const data = node.data
        return (data?.workflowOutputPorts ?? []).map((portName) => {
          const port = data?.outputPorts?.find((item) => item.name === portName)
          return {
            name: data?.outputAliases?.[portName]?.trim() || `${node.id}_${portName}`,
            data_type: port?.dataType ?? 'Artifact',
            source_node_id: node.id,
            source_port: portName,
          }
        })
      })
      const defaultOutputNode = [...graph.nodes].reverse().find((node) => {
        const data = node.data
        return data?.nodeType !== 'data' && !data?.disabled
      })
      const derivedOutputs = explicitOutputNodes.length
        ? explicitOutputs
        : this.outputs.length
          ? [...this.outputs]
          : defaultOutputNode
            ? [
                {
                  name: 'result',
                  data_type: defaultOutputNode.data?.outputPorts?.[0]?.dataType ?? 'Artifact',
                  source_node_id: defaultOutputNode.id,
                  source_port: defaultOutputNode.data?.outputPorts?.[0]?.name ?? 'output',
                },
              ]
            : []
      return {
        workflow_id: this.workflowId ?? this.draftId ?? `workflow_${Date.now()}`,
        version: Math.max(1, this.version + 1),
        name: this.name,
        description: this.description || '由项目工作台创建的 Workflow',
        project_id: this.projectId,
        inputs: [...this.inputs],
        nodes: graph.nodes.map((node) => {
          const data = node.data ?? { tool: '', label: node.id, category: '空间分析', params: {} }
          return {
            id: node.id,
            node_type: data.nodeType ?? 'tool',
            tool_name: data.tool,
            tool_version: data.toolVersion ?? 'v1',
            workflow_id: data.workflowId,
            workflow_version: data.workflowVersion,
            label: data.label,
            position: node.position,
            inputs: data.inputs ?? {},
            params: data.params,
            data_ref: data.dataRef,
            output_aliases: data.outputAliases ?? {},
            retry_policy: { max_attempts: 1, backoff_seconds: [], retryable_errors: [] },
            continue_on_error: false,
            metadata: {
              disabled: Boolean(data.disabled),
              workflow_input_ports: data.workflowInputPorts,
              workflow_output_ports: data.workflowOutputPortDefinitions,
              runtime_tool_name: data.runtimeToolName,
              scenario_tags: data.scenarioTags,
              output_layers: data.outputLayers,
              data_ref: data.dataRef,
            },
          }
        }),
        edges: graph.edges.map((edge) => ({
          id: edge.id,
          source_node_id: edge.source,
          source_port: edge.sourceHandle ?? 'output',
          target_node_id: edge.target,
          target_port: edge.targetHandle ?? 'input',
          metadata: { disabled: Boolean(edge.data?.disabled) },
        })),
        outputs: derivedOutputs,
        metadata: {
          ...this.workflowMetadata,
          ...(this.planningAuditId ? { planning_audit_id: this.planningAuditId } : {}),
          source: this.workflowMetadata.source ?? 'workspace-embedded',
          draft_id: this.draftId,
          revision: this.revision,
        },
        created_by: this.createdBy,
        source_type: this.sourceType,
      }
    },
    async ensureDraft(): Promise<void> {
      if (!isApiMode() || !this.projectId) return
      if (this.draftId) return
      const draft = await createWorkflowDraft(this.buildDefinition(), null, this.conversationId)
      this.draftId = draft.draft_id
      this.revision = draft.revision
    },
    async autosave(): Promise<void> {
      if (!this.dirty || this.draftSaving || !this.projectId) return
      this.draftSaving = true
      try {
        const workflow = this.buildDefinition()
        if (isApiMode()) {
          await this.ensureDraft()
          const draft = await updateWorkflowDraft(this.draftId!, workflow, this.revision)
          this.revision = draft.revision
        } else {
          localStorage.setItem(`qcopilot.workflow.draft:${this.projectId}:${this.draftId ?? 'local'}`, JSON.stringify(workflow))
        }
        this.lastSavedAt = new Date().toISOString()
        this.markClean()
      } catch (error) {
        this.error = error instanceof Error ? error.message : '工作流自动保存失败'
      } finally {
        this.draftSaving = false
      }
    },
    async save(): Promise<void> {
      if (!this.projectId) throw new Error('未选择项目，无法保存工作流')
      if (this.planOnly) throw new Error('当前只有文字任务计划，生成 WorkflowDefinition 后才能保存')
      this.saving = true
      this.error = ''
      try {
        if (isApiMode()) {
          await this.ensureDraft()
          const result = await saveWorkflow(this.buildDefinition())
          this.workflowId = result.workflow_id
          this.version = result.version
          const draft = await updateWorkflowDraft(this.draftId!, this.buildDefinition(), this.revision)
          this.revision = draft.revision
        } else {
          localStorage.setItem(
            `qcopilot.workflow.draft:${this.projectId}:${this.draftId ?? 'local'}`,
            JSON.stringify(this.buildDefinition()),
          )
          this.revision += 1
        }
        this.lastSavedAt = new Date().toISOString()
        this.markClean()
      } catch (error) {
        this.error = error instanceof Error ? error.message : '工作流保存失败'
        throw error
      } finally {
        this.saving = false
      }
    },
    async validate(): Promise<boolean> {
      this.validating = true
      this.validationErrors = []
      this.validationRequiresConfirmation = false
      try {
        if (this.planOnly) {
          this.validationErrors = [{ code: 'WORKFLOW_DEFINITION_PENDING', message: '当前只有文字任务计划，尚未生成可执行工作流。' }]
          this.error = this.validationErrors[0].message
          return false
        }
        const result = await validateWorkflow(this.buildDefinition(), { selectedLayers: this.selectedLayers })
        this.validationErrors = result.issues
          .filter((issue) => issue.severity !== 'warning' && issue.severity !== 'info')
          .map((issue) => ({ code: issue.code, message: issue.message, nodeId: issue.node_id }))
        this.validationRequiresConfirmation = Boolean(result.requires_confirmation)
        return result.valid && this.validationErrors.length === 0
      } catch (error) {
        this.error = error instanceof Error ? error.message : '工作流校验失败'
        return false
      } finally {
        this.validating = false
      }
    },
    async execute(confirmed = false): Promise<void> {
      if (!this.projectId) throw new Error('未选择项目，无法执行工作流')
      if (this.planOnly) throw new Error('当前只有文字任务计划，不能直接执行')
      const graph = this as unknown as { nodes: Node<WorkflowNodeData>[] }
      if (!graph.nodes.length) throw new Error('工作流至少需要一个节点')
      if (!(await this.validate())) throw new Error(this.validationErrors[0]?.message ?? this.error ?? '工作流校验未通过')
      if (this.validationRequiresConfirmation && !confirmed) throw new Error('WORKFLOW_CONFIRM_REQUIRED')
      this.running = true
      this.error = ''
      this.nodeStatuses = Object.fromEntries(graph.nodes.map((node) => [node.id, 'queued']))
      try {
        const result = await executeWorkflow(this.buildDefinition(), confirmed, {
          selectedLayers: this.selectedLayers,
          taskId: this.taskId ?? undefined,
        })
        this.runId = result.run_id
        if (result.status === 'failed') throw new Error(result.error ?? '工作流执行失败')
        if (result.status === 'completed')
          graph.nodes.forEach((node) => {
            this.nodeStatuses[node.id] = 'success'
          })
        const layerStore = useLayerStore()
        // The worker persists result layers in the project layer catalog.  Reload
        // once after a completed run so reopening the project sees the same
        // intermediate/final outputs instead of only the optimistic local copy.
        const catalogReloaded = isApiMode() && result.status === 'completed'
        if (catalogReloaded) await layerStore.load(this.projectId)
        if (!catalogReloaded)
          for (const output of result.layers ?? []) {
            const metadata = output.metadata ?? {}
            const layer: LayerItem = {
              id: output.id,
              name: output.name,
              category: '工作流结果',
              type: output.layer_type === 'raster' ? 'raster' : 'result',
              visible: typeof metadata.visible === 'boolean' ? metadata.visible : true,
              color: '#a855f7',
              isAi: true,
              featureKey: metadata.feature_key === 'prediction' ? 'prediction' : undefined,
              sourceRef: `workflow:${this.workflowId ?? this.draftId ?? 'draft'}`,
              styleKey: output.layer_type === 'raster' ? 'generic' : 'result',
              featureEndpoint: typeof metadata.feature_endpoint === 'string' ? metadata.feature_endpoint : undefined,
              rasterEndpoint: typeof metadata.raster_endpoint === 'string' ? metadata.raster_endpoint : undefined,
              sourceCrs: typeof metadata.crs === 'string' ? metadata.crs : undefined,
              featureTotal: typeof metadata.feature_count === 'number' ? metadata.feature_count : undefined,
            }
            layerStore.addLayer(layer)
          }
        if (result.status !== 'completed') this.startRunEventPolling()
      } catch (error) {
        this.error = error instanceof Error ? error.message : '工作流执行失败'
        throw error
      } finally {
        this.running = false
      }
    },
    startRunEventPolling(): void {
      this.stopRunEventPolling()
      if (!this.runId || typeof window === 'undefined') return
      this.runEventTimer = window.setInterval(() => {
        void this.refreshRunEvents()
      }, 1200)
      void this.refreshRunEvents()
    },
    stopRunEventPolling(): void {
      if (this.runEventTimer !== null && typeof window !== 'undefined') window.clearInterval(this.runEventTimer)
      this.runEventTimer = null
    },
    async refreshRunEvents(): Promise<void> {
      if (!this.runId || !isApiMode()) return
      try {
        const [events, run] = await Promise.all([getWorkflowRunEvents(this.runId, this.runEventSequence), getWorkflowRun(this.runId)])
        for (const event of events) {
          this.runEventSequence = Math.max(this.runEventSequence, event.sequence ?? this.runEventSequence + 1)
          const data = event.data ?? {}
          const nodeId = typeof data.node_id === 'string' ? data.node_id : ''
          if (nodeId && event.event_type.includes('started')) this.nodeStatuses[nodeId] = 'running'
          if (nodeId && event.event_type.includes('completed')) this.nodeStatuses[nodeId] = 'success'
          if (nodeId && (event.event_type.includes('failed') || event.event_type.includes('error'))) this.nodeStatuses[nodeId] = 'failed'
        }
        if (run.node_statuses) this.nodeStatuses = { ...this.nodeStatuses, ...(run.node_statuses as typeof this.nodeStatuses) }
        const layerStore = useLayerStore()
        const terminal = ['completed', 'failed', 'cancelled'].includes(run.status)
        if (run.layers?.length && !terminal) {
          for (const output of run.layers) {
            const metadata = output.metadata ?? {}
            layerStore.addLayer({
              id: output.id,
              name: output.name,
              category: '工作流结果',
              type: output.layer_type === 'raster' ? 'raster' : 'result',
              visible: typeof metadata.visible === 'boolean' ? metadata.visible : true,
              color: '#a855f7',
              isAi: true,
              featureKey: metadata.feature_key === 'prediction' ? 'prediction' : undefined,
              sourceRef: `workflow:${this.workflowId ?? this.draftId ?? 'draft'}`,
              styleKey: output.layer_type === 'raster' ? 'generic' : 'result',
              featureEndpoint: typeof metadata.feature_endpoint === 'string' ? metadata.feature_endpoint : undefined,
              rasterEndpoint: typeof metadata.raster_endpoint === 'string' ? metadata.raster_endpoint : undefined,
              sourceCrs: typeof metadata.crs === 'string' ? metadata.crs : undefined,
              featureTotal: typeof metadata.feature_count === 'number' ? metadata.feature_count : undefined,
            })
          }
        }
        if (terminal) {
          if (isApiMode() && this.projectId) await layerStore.load(this.projectId)
          this.stopRunEventPolling()
          this.running = false
          if (run.status === 'failed') this.error = run.error ?? '工作流执行失败'
        }
      } catch (error) {
        this.error = error instanceof Error ? error.message : '工作流运行状态同步失败'
      }
    },
  },
})
