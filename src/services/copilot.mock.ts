import type {
  CopilotEvent,
  CopilotMode,
  LayerItem,
  MockCopilotResponse,
  QueryResultPayload,
  RagAnswerPayload,
  ReportTaskPayload,
  StatusPayload,
  Task,
  WorkflowPlanPayload,
} from '@/types'
import { makeMessage, now, sleep } from './copilot.helpers'

const queryPayload: QueryResultPayload = {
  title: '成矿概率 > 0.6 区域',
  layerName: '胶东_成矿概率_gt_0.6',
  layerId: 'ai-probability-gt-06',
  resultType: '矢量多边形',
  area: '1,286.35 km²',
  min: '0.60',
  max: '0.97',
  count: '128',
  description: '已从当前项目预测结果中筛选出成矿概率大于 0.6 的区域。',
}

const queryStatus: StatusPayload = {
  title: '智能问数 · 空间数据查询',
  steps: [
    { label: '理解查询意图', done: true },
    { label: '识别区域：胶东', done: true },
    { label: '应用 probability > 0.6', done: true },
    { label: '查询完成', done: true },
  ],
}

const queryLayer: LayerItem = {
  id: queryPayload.layerId,
  name: queryPayload.layerName,
  category: 'AI生成结果',
  type: 'result',
  visible: true,
  color: '#a855f7',
  isAi: true,
  featureKey: 'prediction',
}

const ragPayload: RagAnswerPayload = {
  title: '胶东金矿主要控矿因素分析',
  answer:
    '根据项目知识库，胶东金矿的控矿因素主要集中在区域构造、岩浆热液活动、断裂交汇部位与地球化学异常四个方面。大断裂及其次级构造为成矿流体运移和沉淀提供通道，玲珑花岗岩及其接触带则提供了有利的热液活动背景。',
  sources: [
    { title: '胶东地区金矿成矿规律研究', page: 'P.12-18', type: 'PDF' },
    { title: '山东省区域地质调查报告（胶东地区）', page: 'P.45-52', type: 'PDF' },
    { title: '胶东金矿地球化学数据集', page: 'P.33-40', type: 'XLSX' },
  ],
}

const workflowPlan: WorkflowPlanPayload = {
  title: '断层 2km 范围内 Au > 100 ppb 区域提取',
  steps: [
    { index: 1, label: '输入数据', detail: '加载断层线与 Au 地球化学点' },
    { index: 2, label: '缓冲区分析', detail: '对断层线进行 2km 缓冲区分析' },
    { index: 3, label: '空间裁剪', detail: '筛选缓冲区内的化探点' },
    { index: 4, label: '属性筛选', detail: '保留 Au 含量 > 100 ppb 的点' },
    { index: 5, label: '结果生成', detail: '输出结果图层与统计报表' },
  ],
  estimatedTime: '~ 8 分钟',
}

const reportPayload: ReportTaskPayload = {
  template: '找矿预测报告（标准版）',
  project: '胶东金矿找矿预测项目',
  boundSources: ['地质图', '构造', '化探', '矿床', 'AI 结果', '项目知识库'],
  progress: 47,
  chapters: [
    { title: '数据收集', status: 'completed', progress: 100 },
    { title: '第一章 区域地质概况', status: 'completed', progress: 100 },
    { title: '第二章 数据与方法', status: 'running', progress: 47 },
    { title: '第三章 找矿预测结果', status: 'pending', progress: 0 },
  ],
}

export async function sendCopilotMock(mode: CopilotMode, message: string, signal?: AbortSignal): Promise<MockCopilotResponse> {
  await sleep(650, signal)
  const lowerMessage = message.toLowerCase()
  const isQuery = mode === 'query' || lowerMessage.includes('概率') || lowerMessage.includes('查询') || lowerMessage.includes('区域')

  if (isQuery) {
    const status = makeMessage('status', '查询任务已完成。', queryStatus)
    const result = makeMessage('query_result', queryPayload.description, queryPayload)
    return { messages: [status, result], addableLayer: queryLayer }
  }

  if (mode === 'chat') {
    return {
      messages: [
        makeMessage(
          'text',
          '斑岩型铜矿是一类与斑岩体及其热液系统密切相关的铜矿床，常见特征包括浸染状矿化、细脉浸染状矿化，以及明显的蚀变分带。勘查中通常会综合分析岩浆岩、构造、蚀变和地球化学异常。',
        ),
      ],
    }
  }

  if (mode === 'rag' || lowerMessage.includes('知识库') || lowerMessage.includes('控矿因素')) {
    return { messages: [makeMessage('rag_answer', ragPayload.answer, ragPayload)] }
  }

  if (mode === 'workflow' || lowerMessage.includes('工作流') || lowerMessage.includes('缓冲区')) {
    return { messages: [makeMessage('workflow_plan', '已为您规划空间分析工作流。', workflowPlan)] }
  }

  if (mode === 'report' || lowerMessage.includes('报告')) {
    return { messages: [makeMessage('report_task', '报告配置已准备完成。', reportPayload)] }
  }

  if (lowerMessage.includes('qgis') || lowerMessage.includes('坡度')) {
    return { messages: [makeMessage('workflow_plan', '已为您规划空间分析工作流。', workflowPlan)] }
  }

  return {
    messages: [
      makeMessage('text', `已收到您的任务：“${message}”。当前演示优先支持智能问数场景，您也可以切换到“智能问数”模式查看地图联动结果。`),
    ],
  }
}

export async function* streamCopilotMock(
  mode: CopilotMode,
  message: string,
  projectId = 'project_001',
  signal?: AbortSignal,
): AsyncGenerator<CopilotEvent> {
  const task: Task = {
    id: `task_${Date.now()}`,
    projectId,
    type: mode,
    status: 'running',
    progress: 4,
    startedAt: new Date().toISOString(),
  }
  yield { type: 'task.start', data: { task } }
  if (!(await sleep(160, signal))) {
    task.status = 'cancelled'
    task.message = '任务已停止'
    task.completedAt = now()
    yield {
      type: 'task.error',
      data: { task, label: '任务已取消', message: makeMessage('status', '任务已停止生成。', { title: '任务已取消', steps: [] }) },
    }
    return
  }
  yield {
    type: 'router.result',
    data: { mode, capability: mode, label: `已选择${mode}` },
  }
  if (mode === 'workflow' || mode === 'report') {
    yield {
      type: mode === 'workflow' ? 'planner.result' : 'tool.start',
      data: {
        label: mode === 'workflow' ? '已生成工作流规划' : '正在准备报告生成',
        taskPatch: { id: task.id, progress: 16, message: mode === 'workflow' ? '正在规划节点与参数' : '正在准备报告生成' },
      },
    }
  }
  if (!(await sleep(160, signal))) {
    task.status = 'cancelled'
    task.message = '任务已停止'
    task.completedAt = now()
    yield {
      type: 'task.error',
      data: { task, label: '任务已取消', message: makeMessage('status', '任务已停止生成。', { title: '任务已取消', steps: [] }) },
    }
    return
  }
  const response = await sendCopilotMock(mode, message, signal)
  if (signal?.aborted) {
    task.status = 'cancelled'
    task.message = '任务已停止'
    task.completedAt = now()
    yield {
      type: 'task.error',
      data: { task, label: '任务已取消', message: makeMessage('status', '任务已停止生成。', { title: '任务已取消', steps: [] }) },
    }
    return
  }
  for (const [index, result] of response.messages.entries()) {
    const progress = Math.min(92, 25 + index * 18)
    const taskPatch = { id: task.id, progress, message: result.content ?? '正在处理结构化结果' }
    if (result.type === 'text' && result.content) {
      const chunks = result.content.match(/.{1,18}/gu) ?? [result.content]
      for (const chunk of chunks) {
        yield { type: 'message.delta', data: { messageId: result.id, delta: chunk, taskPatch } }
        if (!(await sleep(55, signal))) {
          task.status = 'cancelled'
          task.message = '任务已停止'
          task.completedAt = now()
          yield {
            type: 'task.error',
            data: { task, label: '任务已取消', message: makeMessage('status', '任务已停止生成。', { title: '任务已取消', steps: [] }) },
          }
          return
        }
      }
    } else {
      const eventType: CopilotEvent['type'] =
        result.type === 'query_result'
          ? 'query.result'
          : result.type === 'rag_answer'
            ? 'rag.citation'
            : result.type === 'workflow_plan'
              ? 'workflow.generated'
              : result.type === 'report_task'
                ? 'report.progress'
                : result.type === 'mcp_tool'
                  ? 'mcp.tool.complete'
                  : index === 0
                    ? 'tool.complete'
                    : 'tool.progress'
      yield { type: eventType, data: { message: result, progress, taskPatch } }
      if (!(await sleep(180, signal))) {
        task.status = 'cancelled'
        task.message = '任务已停止'
        task.completedAt = now()
        yield {
          type: 'task.error',
          data: { task, label: '任务已取消', message: makeMessage('status', '任务已停止生成。', { title: '任务已取消', steps: [] }) },
        }
        return
      }
    }
  }
  if (response.addableLayer)
    yield {
      type: 'layer.created',
      data: {
        resultLayer: response.addableLayer,
        progress: 96,
        taskPatch: { id: task.id, progress: 96, message: `已创建结果图层 ${response.addableLayer.name}` },
      },
    }
  task.status = 'completed'
  task.progress = 100
  task.completedAt = new Date().toISOString()
  yield { type: 'task.complete', data: { task } }
}
