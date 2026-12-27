import type {
  ConfirmationPayload,
  CopilotEvent,
  CopilotMessage,
  CopilotMode,
  LayerItem,
  ReportTaskPayload,
  Task,
  WorkflowExecutionPayload,
  WorkflowPlanPayload,
} from '@/types'
import { apiBaseUrl, apiFetch, apiRequestHeaders, assertApiRuntimeConfig, assertProjectContext } from '@/api/client'
import { readSse } from '@/api/sse'
import { makeMessage, now } from './copilot.helpers'
const apiEventTypes = new Set<CopilotEvent['type']>([
  'task.start',
  'mode.resolved',
  'router.start',
  'router.result',
  'planner.start',
  'planner.result',
  'planner.validation',
  'tool.start',
  'tool.progress',
  'tool.complete',
  'tool.error',
  'message.delta',
  'message.complete',
  'query.result',
  'layer.created',
  'artifact.created',
  'rag.citation',
  'rag.query.analyzed',
  'rag.kb.resolved',
  'rag.vector.completed',
  'rag.lexical.completed',
  'rag.fusion.completed',
  'rag.rerank.completed',
  'rag.evidence.ready',
  'rag.citation.ready',
  'rag.answer.delta',
  'rag.complete',
  'workflow.generated',
  'user.confirmation.required',
  'task.waiting_user',
  'task.resumed',
  'workflow.node.start',
  'workflow.node.complete',
  'report.progress',
  'mcp.tool.start',
  'mcp.tool.complete',
  'task.complete',
  'task.timed_out',
  'task.error',
  'conversation.updated',
])

export const apiTask = (value: Record<string, unknown>): Task => ({
  id: String(value.id ?? ''),
  projectId: String(value.project_id ?? value.projectId ?? ''),
  conversationId: value.conversation_id ? String(value.conversation_id) : value.conversationId ? String(value.conversationId) : undefined,
  type: (value.type === 'auto' ? 'auto' : (value.type ?? 'chat')) as Task['type'],
  status: (value.status ?? 'running') as Task['status'],
  progress: Number(value.progress ?? 0),
  message: value.message ? String(value.message) : undefined,
  startedAt: value.started_at ? String(value.started_at) : value.startedAt ? String(value.startedAt) : undefined,
  completedAt: value.completed_at ? String(value.completed_at) : value.completedAt ? String(value.completedAt) : undefined,
  userMessage: value.user_message ? String(value.user_message) : value.userMessage ? String(value.userMessage) : undefined,
})

const apiLayer = (layer: Record<string, unknown>): LayerItem => ({
  id: String(layer.id ?? 'ai_layer_001'),
  name: String(layer.name ?? 'AI 结果图层'),
  category: 'AI生成结果',
  type: layer.type === 'raster' ? 'raster' : 'result',
  visible: layer.visible !== false,
  color: '#a855f7',
  isAi: true,
  featureKey: 'prediction',
  resultId: layer.result_id ? String(layer.result_id) : undefined,
  featureEndpoint: layer.feature_endpoint ? String(layer.feature_endpoint) : undefined,
})

export const apiQueryMessage = (result: Record<string, unknown>): CopilotMessage => {
  const layer = (result.layer ?? {}) as Record<string, unknown>
  const statistics = (result.statistics ?? {}) as Record<string, unknown>
  const columns = Array.isArray(result.columns) ? (result.columns as Array<Record<string, unknown>>) : []
  const rows = Array.isArray(result.rows) ? (result.rows as Array<Record<string, unknown>>) : []
  const spatial = result.spatial as Record<string, unknown> | null
  const queryPlan = (result.query_plan ?? result.plan) as Record<string, unknown> | undefined
  const intent = result.intent as Record<string, unknown> | undefined
  const regionHints = Array.isArray(intent?.region_hints) ? intent.region_hints.map(String) : []
  const waiting = result.status === 'waiting_user' || Boolean(result.requires_confirmation)
  const queryType = String(result.query_type ?? 'data_query')
  const totalReturned = Number(result.total_returned ?? statistics.row_count ?? rows.length)
  const layerId = layer.id ? String(layer.id) : ''
  const title = String(result.title ?? layer.name ?? (waiting ? '智能问数计划' : '查询结果'))
  const description = waiting
    ? String(result.question ?? '查询计划已生成，请确认后执行。')
    : layerId
      ? `已从当前项目完成${queryType === 'attribute' ? '属性' : '空间'}查询，返回 ${totalReturned} 条结果。`
      : `查询完成，共返回 ${totalReturned} 条结果。`
  return makeMessage('query_result', description, {
    title,
    layerName: layerId ? String(layer.name ?? 'AI 查询结果') : waiting ? '待确认查询' : '无结果图层',
    layerId,
    resultType: waiting ? '查询计划' : spatial ? `矢量${String(spatial.geometry_type ?? '要素')}` : '属性表',
    area: statistics.area_km2 !== undefined ? `${String(statistics.area_km2)} km²` : '--',
    min: statistics.min !== undefined ? String(statistics.min) : '--',
    max: statistics.max !== undefined ? String(statistics.max) : '--',
    count: waiting ? '--' : String(totalReturned),
    description,
    requiresConfirmation: waiting,
    planHash: result.plan_hash ? String(result.plan_hash) : undefined,
    question: waiting ? description : undefined,
    regionHints: regionHints.length ? regionHints : undefined,
    queryMessage: result.message ? String(result.message) : result.query_message ? String(result.query_message) : undefined,
    resultId: result.result_id ? String(result.result_id) : undefined,
    queryType,
    columns: columns.map((column) => ({
      name: String(column.name ?? ''),
      displayName: column.display_name ? String(column.display_name) : undefined,
    })),
    rows,
    totalReturned,
    truncated: Boolean(result.truncated),
    statistics: Object.fromEntries(
      Object.entries(statistics).filter(([, value]) => typeof value === 'string' || typeof value === 'number'),
    ) as Record<string, number | string>,
    featureEndpoint: spatial?.feature_endpoint ? String(spatial.feature_endpoint) : undefined,
    spatial: spatial
      ? {
          geometryType: String(spatial.geometry_type ?? ''),
          srid: Number(spatial.srid ?? 0),
          featureCount: Number(spatial.feature_count ?? totalReturned),
          bbox: Array.isArray(spatial.bbox) ? spatial.bbox.map(Number) : undefined,
        }
      : undefined,
    queryPlan: queryPlan
      ? {
          query_type: queryPlan.query_type ? String(queryPlan.query_type) : undefined,
          data_source_id: queryPlan.data_source_id ? String(queryPlan.data_source_id) : undefined,
          base_table: queryPlan.base_table ? String(queryPlan.base_table) : undefined,
          joins: Array.isArray(queryPlan.joins)
            ? (queryPlan.joins as Array<Record<string, unknown>>).map((join) => ({
                table: join.table ? String(join.table) : undefined,
                alias: join.alias ? String(join.alias) : undefined,
                relation: join.relation ? String(join.relation) : undefined,
                on: join.on ? String(join.on) : undefined,
              }))
            : undefined,
          filters: Array.isArray(queryPlan.filters)
            ? (queryPlan.filters as Array<Record<string, unknown>>).map((filter) => ({
                table: filter.table ? String(filter.table) : undefined,
                column: filter.column ? String(filter.column) : undefined,
                operator: filter.operator ? String(filter.operator) : undefined,
                value: filter.value,
                value2: filter.value2,
              }))
            : undefined,
          spatial_plan:
            queryPlan.spatial_plan && typeof queryPlan.spatial_plan === 'object'
              ? (() => {
                  const spatialPlan = queryPlan.spatial_plan as Record<string, unknown>
                  return {
                    relation: spatialPlan.relation ? String(spatialPlan.relation) : undefined,
                    source_table: spatialPlan.source_table ? String(spatialPlan.source_table) : undefined,
                    source_geometry: spatialPlan.source_geometry ? String(spatialPlan.source_geometry) : undefined,
                    target_table: spatialPlan.target_table ? String(spatialPlan.target_table) : undefined,
                    target_geometry: spatialPlan.target_geometry ? String(spatialPlan.target_geometry) : undefined,
                    distance_meters: spatialPlan.distance_meters !== undefined ? Number(spatialPlan.distance_meters) : undefined,
                    target_srid: spatialPlan.target_srid !== undefined ? Number(spatialPlan.target_srid) : undefined,
                    target_geometry_wkt: spatialPlan.target_geometry_wkt ? String(spatialPlan.target_geometry_wkt) : undefined,
                  }
                })()
              : undefined,
          projections: Array.isArray(queryPlan.projections)
            ? (queryPlan.projections as Array<Record<string, unknown>>).map((projection) => ({
                column: projection.column ? String(projection.column) : undefined,
                alias: projection.alias ? String(projection.alias) : undefined,
                aggregate: projection.aggregate ? String(projection.aggregate) : undefined,
              }))
            : undefined,
          group_by: Array.isArray(queryPlan.group_by) ? queryPlan.group_by.map(String) : undefined,
          order_by: Array.isArray(queryPlan.order_by)
            ? (queryPlan.order_by as Array<Record<string, unknown>>).map((order) => ({
                table: order.table ? String(order.table) : undefined,
                column: order.column ? String(order.column) : undefined,
                direction: order.direction ? String(order.direction) : undefined,
              }))
            : undefined,
          limit: queryPlan.limit !== undefined ? Number(queryPlan.limit) : undefined,
          output_type: queryPlan.output_type ? String(queryPlan.output_type) : undefined,
          explanation: queryPlan.explanation ? String(queryPlan.explanation) : undefined,
        }
      : undefined,
  })
}

const intentLabels: Record<string, string> = {
  general_chat: '智能问答',
  data_query: '智能问数',
  knowledge_rag: '知识库问答',
  workflow: '工作流规划',
  report: '报告生成',
  mcp: 'MCP',
  mixed: '组合任务',
  file_analysis: '文件分析',
}

const apiPlanMessage = (payload: Record<string, unknown>): CopilotMessage => {
  // `tool.complete` wraps handler output in ToolResult.data while planner
  // events put the TaskPlan at the event root.  Normalize both envelopes so
  // the workbench receives the real WorkflowDefinition when one exists.
  const toolData = payload.data && typeof payload.data === 'object' ? (payload.data as Record<string, unknown>) : payload
  const plan = (toolData.plan ?? toolData) as Record<string, unknown>
  const definition = (plan.workflow ?? toolData.workflow ?? payload.workflow) as Record<string, unknown> | undefined
  const validation =
    toolData.validation && typeof toolData.validation === 'object' ? (toolData.validation as Record<string, unknown>) : undefined
  const validationStatus =
    plan.validation_status === 'valid' || plan.validation_status === 'invalid'
      ? plan.validation_status
      : validation?.valid === false
        ? 'invalid'
        : validation?.valid === true
          ? 'valid'
          : 'pending'
  const rawSteps = Array.isArray(plan.steps) ? (plan.steps as Array<Record<string, unknown>>) : []
  const steps = rawSteps.length
    ? rawSteps
    : Array.isArray(definition?.nodes)
      ? (definition.nodes as Array<Record<string, unknown>>).map((node, index) => ({
          order: index + 1,
          action: String(node.label ?? node.tool_name ?? `节点 ${index + 1}`),
          description: String(node.description ?? node.tool_name ?? ''),
        }))
      : []
  const workflowPayload: WorkflowPlanPayload = {
    title: String(plan.goal ?? plan.summary ?? 'QCopilot 任务规划'),
    planningGoal: plan.goal ? String(plan.goal) : undefined,
    summary: String(plan.summary ?? ''),
    draftId: plan.draft_id ? String(plan.draft_id) : undefined,
    workflowId: plan.workflow_id ? String(plan.workflow_id) : undefined,
    revision: plan.revision ? Number(plan.revision) : undefined,
    projectId: plan.project_id ? String(plan.project_id) : undefined,
    sourceTaskId: plan.task_id ? String(plan.task_id) : undefined,
    definition,
    definitionStatus:
      Array.isArray(definition?.nodes) && definition.nodes.length > 0 ? (validationStatus === 'invalid' ? 'invalid' : 'ready') : 'pending',
    canOpenWorkbench: Array.isArray(definition?.nodes) && definition.nodes.length > 0,
    validationStatus,
    planningStatus:
      plan.status === 'ready' || plan.status === 'needs_input' || plan.status === 'ambiguous' || plan.status === 'unsupported'
        ? plan.status
        : undefined,
    planningSource: plan.source === 'reused' || plan.source === 'generated' ? plan.source : undefined,
    sourceWorkflowId: plan.reused_workflow_id ? String(plan.reused_workflow_id) : undefined,
    sourceWorkflowVersion: plan.reused_workflow_version ? Number(plan.reused_workflow_version) : undefined,
    planningMessage: plan.message ? String(plan.message) : undefined,
    planningAuditId: plan.planning_audit_id ? String(plan.planning_audit_id) : undefined,
    repairAttempts: plan.repair_attempts !== undefined ? Number(plan.repair_attempts) : undefined,
    missingInputs: Array.isArray(plan.missing_inputs) ? plan.missing_inputs.map(String) : undefined,
    candidateWorkflows: Array.isArray(plan.candidates)
      ? (plan.candidates as Array<Record<string, unknown>>).map((candidate) => ({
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
      : undefined,
    validationErrors: Array.isArray(plan.validation_errors)
      ? (plan.validation_errors as Array<Record<string, unknown>>).map((item) => ({
          code: item.code ? String(item.code) : undefined,
          message: String(item.message ?? '工作流校验失败'),
          nodeId: item.node_id ? String(item.node_id) : undefined,
        }))
      : Array.isArray(validation?.issues)
        ? (validation.issues as Array<Record<string, unknown>>).map((item) => ({
            code: item.code ? String(item.code) : undefined,
            message: String(item.message ?? '工作流校验失败'),
            nodeId: item.node_id ? String(item.node_id) : undefined,
          }))
        : [],
    steps: steps.map((step, index) => {
      const value = step as Record<string, unknown>
      return {
        index: Number(value.order ?? index + 1),
        label: String(value.action ?? value.tool_name ?? '执行步骤'),
        detail: String(value.description ?? value.tool_name ?? ''),
      }
    }),
    estimatedTime: `约 ${Math.max(1, steps.length * 2)} 分钟`,
  }
  return makeMessage('workflow_plan', String(plan.summary ?? '已生成结构化任务计划。'), workflowPayload)
}

const apiWorkflowExecutionMessage = (payload: Record<string, unknown>): CopilotMessage => {
  const toolData = payload.data && typeof payload.data === 'object' ? (payload.data as Record<string, unknown>) : payload
  const statuses = (toolData.node_statuses && typeof toolData.node_statuses === 'object' ? toolData.node_statuses : {}) as Record<
    string,
    unknown
  >
  const rawStatus = String(toolData.status ?? 'queued')
  const steps = Object.entries(statuses).map(([id, value]) => {
    const status = String(value)
    return {
      label: id,
      status: status === 'completed' || status === 'success' ? 'completed' : status === 'running' ? 'running' : 'pending',
    } as WorkflowExecutionPayload['steps'][number]
  })
  const progress = typeof toolData.progress === 'number' ? toolData.progress : rawStatus === 'completed' ? 100 : 0
  const execution: WorkflowExecutionPayload = {
    title: String(toolData.workflow_id ?? 'GIS 工作流执行'),
    runId: toolData.run_id ? String(toolData.run_id) : undefined,
    workflowId: toolData.workflow_id ? String(toolData.workflow_id) : undefined,
    steps,
    progress,
  }
  return makeMessage('workflow_execution', rawStatus === 'failed' ? '工作流执行失败。' : '工作流正在执行。', execution)
}

const apiReportMessage = (payload: Record<string, unknown>): CopilotMessage => {
  const toolData = payload.data && typeof payload.data === 'object' ? (payload.data as Record<string, unknown>) : payload
  const status = String(toolData.status ?? 'planned')
  const rawSections = Array.isArray(toolData.sections) ? (toolData.sections as Array<Record<string, unknown>>) : []
  const missing = Array.isArray(toolData.missingRequirements)
    ? (toolData.missingRequirements as Array<Record<string, unknown>>).map((item) =>
        String(item.message ?? item.requirement_id ?? '缺少报告依赖'),
      )
    : []
  const runId = toolData.runId ? String(toolData.runId) : undefined
  const reportPayload: ReportTaskPayload = {
    taskId: payload.task_id ? String(payload.task_id) : undefined,
    runId,
    planId: toolData.planId ? String(toolData.planId) : undefined,
    reportId: toolData.reportId ? String(toolData.reportId) : undefined,
    projectId: toolData.projectId ? String(toolData.projectId) : undefined,
    template: String(toolData.title ?? toolData.template_id ?? '报告模板'),
    project: String(toolData.project_id ?? toolData.projectId ?? '当前项目'),
    boundSources: Array.isArray(toolData.availableSources) ? (toolData.availableSources as unknown[]).map(String) : [],
    progress: runId && status === 'completed' ? 100 : runId ? 5 : 0,
    missingRequirements: missing,
    requiresGeneration: !runId && status === 'planned' && missing.length === 0,
    status:
      status === 'waiting_dependency'
        ? 'waiting_dependency'
        : status === 'completed'
          ? 'completed'
          : status === 'failed'
            ? 'failed'
            : runId
              ? 'running'
              : 'pending',
    chapters: rawSections.map((section) => ({
      title: String(section.title ?? section.section_key ?? '报告章节'),
      status: status === 'waiting_dependency' ? 'waiting_dependency' : 'pending',
      progress: 0,
    })),
  }
  if (reportPayload.chapters.length === 0) {
    reportPayload.chapters = [
      {
        title: runId ? '报告生成任务' : '报告规划',
        status:
          reportPayload.status === 'waiting_dependency'
            ? 'waiting_dependency'
            : reportPayload.status === 'completed'
              ? 'completed'
              : reportPayload.status === 'failed'
                ? 'failed'
                : reportPayload.status === 'running'
                  ? 'running'
                  : 'pending',
        progress: reportPayload.progress,
      },
    ]
  }
  const content = runId
    ? '报告生成任务已提交，正在等待报告 Worker 处理。'
    : missing.length
      ? '报告规划完成，但仍缺少必要资料。'
      : '报告规划完成，请确认后开始生成。'
  return makeMessage('report_task', content, reportPayload)
}

const apiConfirmationMessage = (payload: Record<string, unknown>, taskId: string): CopilotMessage => {
  const plan = (payload.plan ?? {}) as ConfirmationPayload['plan']
  return makeMessage('confirmation', '工作流任务计划已生成，请确认后继续生成并执行。', {
    taskId,
    title: String(plan?.goal ?? 'QCopilot 已生成工作流'),
    question: '确认后系统将根据已选图层生成并校验真实算法节点，再继续执行。',
    plan,
  })
}

const apiStatusMessage = (eventType: CopilotEvent['type'], payload: Record<string, unknown>): CopilotMessage => {
  const intent = String(payload.intent ?? payload.capability ?? '')
  const label = intentLabels[intent] ?? String(payload.label ?? '智能体执行状态')
  const title =
    eventType === 'router.result' ? `自动模式 · 已识别${label}` : `QCopilot · ${String(payload.message ?? payload.tool_name ?? label)}`
  return makeMessage('status', title, {
    title,
    steps: [
      { label: '识别任务类型', done: eventType === 'router.result' },
      { label, done: eventType === 'router.result' },
    ],
  })
}

const apiToolErrorMessage = (payload: Record<string, unknown>): CopilotMessage => {
  const rawError = payload.error
  const errorMessage =
    typeof rawError === 'object' && rawError !== null
      ? String((rawError as Record<string, unknown>).message ?? payload.message ?? '工具执行失败。')
      : String(payload.message ?? rawError ?? '工具执行失败。')
  return makeMessage('error', errorMessage)
}

const apiRagAnswerMessage = (payload: Record<string, unknown>): CopilotMessage => {
  const citations = Array.isArray(payload.citations) ? (payload.citations as Array<Record<string, unknown>>) : []
  const answer = String(payload.answer ?? '知识库检索已完成。')
  return makeMessage('rag_answer', answer, {
    title: String(payload.query ?? '项目知识库检索'),
    answer,
    noEvidence: Boolean(payload.no_evidence),
    warnings: Array.isArray(payload.warnings) ? payload.warnings.map(String) : [],
    answerValidation:
      payload.answer_validation && typeof payload.answer_validation === 'object'
        ? (payload.answer_validation as Record<string, unknown>)
        : undefined,
    sources: citations.map((citation) => {
      const pageStart = Number(citation.page_start ?? 0)
      const pageEnd = Number(citation.page_end ?? pageStart)
      const page = pageStart > 0 && pageEnd > pageStart ? `P.${pageStart}-${pageEnd}` : pageStart > 0 ? `P.${pageStart}` : '页码未标注'
      return {
        title: String(citation.document_title ?? citation.document_id ?? '知识库来源'),
        page,
        knowledgeBase: String(citation.knowledge_base_name ?? citation.knowledge_base_id ?? '项目知识库'),
        chunk: citation.chunk_position ? `分段 ${citation.chunk_position}` : String(citation.chunk_id ?? '分块未标注'),
        type: String(citation.document_title ?? '')
          .toLowerCase()
          .endsWith('.pdf')
          ? 'PDF'
          : '知识库来源',
      }
    }),
  })
}

export const mapApiEvent = (
  eventType: CopilotEvent['type'],
  payload: Record<string, unknown>,
  taskId = '',
  conversationId?: string,
  sequence?: number,
  eventId?: string,
): CopilotEvent => {
  const eventData: CopilotEvent['data'] = { conversationId, taskId, eventId, sequence }
  if (payload.task) eventData.task = apiTask(payload.task as Record<string, unknown>)
  if (payload.delta) eventData.delta = String(payload.delta)
  if (payload.message_id) eventData.messageId = String(payload.message_id)
  if (eventType === 'message.complete' && payload.content !== undefined) {
    eventData.message = {
      // The graph uses the task id as the streaming message id. Reuse it
      // when the provider omits an explicit message id so the terminal
      // task.complete event updates the same answer instead of appending a
      // second assistant message.
      id: String(payload.message_id ?? taskId ?? `message_${Date.now()}`),
      role: 'assistant',
      type: 'text',
      content: String(payload.content),
      createdAt: now(),
    }
  }
  if (payload.mode) eventData.mode = payload.mode as CopilotMode
  if (payload.capability) eventData.capability = payload.capability as CopilotMode
  if (payload.label) eventData.label = String(payload.label)
  if (payload.progress !== undefined) eventData.progress = Number(payload.progress)
  if (payload.taskPatch && typeof payload.taskPatch === 'object') {
    const patch = payload.taskPatch as Record<string, unknown>
    const taskPatch: Partial<Task> = { id: String(patch.id ?? taskId) }
    if (patch.status) taskPatch.status = String(patch.status) as Task['status']
    if (patch.progress !== undefined) taskPatch.progress = Number(patch.progress)
    if (patch.message) taskPatch.message = String(patch.message)
    eventData.taskPatch = taskPatch
  }
  if (payload.layer) eventData.resultLayer = apiLayer(payload.layer as Record<string, unknown>)
  if (eventType === 'query.result' && payload.result) eventData.message = apiQueryMessage(payload.result as Record<string, unknown>)
  if (eventType === 'router.result') eventData.message = apiStatusMessage(eventType, payload)
  if (eventType === 'planner.result' || eventType === 'workflow.generated') eventData.message = apiPlanMessage(payload)
  if (eventType === 'tool.complete' && payload.result && typeof payload.result === 'object') {
    const result = payload.result as Record<string, unknown>
    if (String(result.tool_name ?? '') === 'report.plan') eventData.message = apiReportMessage(result)
    if (String(result.tool_name ?? '') === 'report.generate') eventData.message = apiReportMessage(result)
    if (String(result.tool_name ?? '') === 'workflow.execute') eventData.message = apiWorkflowExecutionMessage(result)
  }
  if (eventType === 'report.progress') eventData.message = apiReportMessage(payload)
  if (eventType === 'tool.error') eventData.message = apiToolErrorMessage(payload)
  if (eventType === 'rag.citation.ready') eventData.message = apiRagAnswerMessage(payload)
  if (eventType === 'user.confirmation.required') {
    eventData.confirmation = { taskId, title: 'QCopilot 已生成工作流', plan: payload.plan as ConfirmationPayload['plan'] }
    eventData.message = apiConfirmationMessage(payload, taskId)
  }
  if (eventType === 'task.waiting_user') {
    const question = String(payload.question ?? '请补充任务上下文。')
    if (!payload.query_plan_confirmation) {
      eventData.confirmation = { taskId, title: '需要补充任务信息', question }
      eventData.message = makeMessage('status', question, { title: '等待补充任务信息', steps: [{ label: question, done: false }] })
    }
  }
  if (eventType === 'task.complete' && typeof payload.answer === 'string' && payload.answer.trim()) {
    // message.delta/message.complete already render the final answer during
    // the normal stream. Keep a deterministic id here so task.complete is an
    // idempotent update (and also works as a fallback when no message event
    // was emitted, such as a restored terminal task).
    eventData.message = {
      id: String(taskId || `message_${Date.now()}`),
      role: 'assistant',
      type: 'text',
      content: payload.answer.trim(),
      createdAt: now(),
    }
  }
  if (eventType === 'task.error') {
    const task = payload.task as Record<string, unknown> | undefined
    eventData.message = makeMessage('error', String(payload.message ?? task?.message ?? '任务执行失败，请稍后重试。'))
  }
  if (eventType === 'task.timed_out') {
    eventData.taskPatch = {
      id: taskId,
      status: 'timed_out',
      message: '任务执行超时，请重新提交；GIS 请求请切换到“工作流规划”模式。',
    }
    eventData.message = makeMessage(
      'error',
      '任务执行超时，请重新提交；GIS 请求请切换到“工作流规划”模式。',
    )
  }
  if (eventType === 'conversation.updated') {
    if (payload.title) eventData.conversationTitle = String(payload.title)
    if (payload.updated_at) eventData.conversationUpdatedAt = String(payload.updated_at)
  }
  return { type: eventType, data: eventData }
}

const parseApiFrame = (frame: string): CopilotEvent | null => {
  const dataLine = frame.split(/\r?\n/).find((line) => line.startsWith('data:'))
  if (!dataLine) return null
  const envelope = JSON.parse(dataLine.slice(5).trim()) as {
    event: string
    task_id?: string
    conversation_id?: string
    sequence?: number
    event_id?: string
    data?: Record<string, unknown>
  }
  if (!apiEventTypes.has(envelope.event as CopilotEvent['type'])) return null
  return mapApiEvent(
    envelope.event as CopilotEvent['type'],
    envelope.data ?? {},
    String(envelope.task_id ?? ''),
    envelope.conversation_id,
    envelope.sequence,
    envelope.event_id,
  )
}

async function* readApiEvents(response: Response): AsyncGenerator<CopilotEvent> {
  for await (const frame of readSse(response)) {
    const event = parseApiFrame(`event: ${frame.event}\ndata: ${frame.data}`)
    if (event) yield event
  }
}

export async function* streamCopilotApi(
  mode: CopilotMode,
  message: string,
  projectId: string,
  signal?: AbortSignal,
  conversationId?: string,
  selectedLayerIds: string[] = [],
): AsyncGenerator<CopilotEvent> {
  assertApiRuntimeConfig()
  assertProjectContext(projectId)
  const response = await apiFetch(`${apiBaseUrl}/copilot/chat/stream`, {
    method: 'POST',
    headers: apiRequestHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      project_id: projectId,
      conversation_id: conversationId,
      mode,
      message,
      attachments: [],
      selected_layer_ids: selectedLayerIds,
      client_context: mode === 'query' ? { query_confirmation: true } : {},
    }),
    signal,
  })
  yield* readApiEvents(response)
}

export async function* streamCopilotResumeApi(
  taskId: string,
  approved: boolean,
  projectId: string,
  signal?: AbortSignal,
): AsyncGenerator<CopilotEvent> {
  assertApiRuntimeConfig()
  assertProjectContext(projectId)
  const response = await apiFetch(`${apiBaseUrl}/tasks/${taskId}/confirm`, {
    method: 'POST',
    headers: apiRequestHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ approved, payload: {} }),
    signal,
  })
  yield* readApiEvents(response)
}
