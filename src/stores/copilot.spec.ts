// @vitest-environment jsdom

import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it } from 'vitest'
import { useCopilotStore } from './copilot'
import type { CopilotEvent, CopilotMode, RagAnswerPayload, Task } from '@/types'

const task = (status: Task['status'] = 'running'): Task => ({
  id: 'task-answer-001',
  projectId: 'project-001',
  type: 'chat',
  status,
  progress: status === 'completed' ? 100 : 1,
})

describe('copilot unified answer aggregation', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('merges routing, RAG citations, streaming and completion into one response', () => {
    const store = useCopilotStore()
    const ragPayload: RagAnswerPayload = {
      title: '知识库检索',
      answer: '最终回答',
      sources: [{ title: '法规.pdf', page: 'P.5', type: 'PDF', knowledgeBase: '法规库', chunk: '分段 2' }],
    }
    store.handleEvent({ type: 'task.start', data: { task: task() } })
    store.handleEvent({
      type: 'router.result',
      data: {
        taskId: task().id,
        capability: 'knowledge_rag' as unknown as CopilotMode,
      },
    } as unknown as CopilotEvent)
    store.handleEvent({
      type: 'rag.citation.ready',
      data: {
        taskId: task().id,
        message: { id: 'rag-001', role: 'assistant', type: 'rag_answer', payload: ragPayload, createdAt: new Date().toISOString() },
      },
    })
    store.handleEvent({ type: 'message.delta', data: { taskId: task().id, messageId: task().id, delta: '最终回答' } })
    store.handleEvent({
      type: 'message.complete',
      data: {
        taskId: task().id,
        message: { id: task().id, role: 'assistant', type: 'text', content: '最终回答', createdAt: new Date().toISOString() },
      },
    })
    store.handleEvent({ type: 'task.complete', data: { task: task('completed') } })

    const responses = store.messages.filter((message) => message.type === 'response')
    expect(responses).toHaveLength(1)
    expect(store.messages.filter((message) => message.role === 'assistant')).toHaveLength(1)
    expect(responses[0].payload).toMatchObject({ mode: 'rag', status: 'completed', content: '最终回答' })
    expect((responses[0].payload as { sections: unknown[] }).sections).toHaveLength(1)
  })

  it('keeps a failed task visible as one response card', () => {
    const store = useCopilotStore()
    store.handleEvent({ type: 'task.start', data: { task: task() } })
    store.handleEvent({
      type: 'task.error',
      data: {
        task: { ...task(), status: 'failed', message: '模型服务暂时不可用，请稍后重试。' },
        message: {
          id: 'error-001',
          role: 'assistant',
          type: 'error',
          content: '模型服务暂时不可用，请稍后重试。',
          createdAt: new Date().toISOString(),
        },
      },
    })

    const responses = store.messages.filter((message) => message.type === 'response')
    expect(responses).toHaveLength(1)
    expect(responses[0].payload).toMatchObject({ status: 'failed', error: '模型服务暂时不可用，请稍后重试。' })
  })

  it('turns a reconciled timeout into a terminal error instead of leaving a spinner', () => {
    const store = useCopilotStore()
    store.handleEvent({ type: 'task.start', data: { task: task() } })
    store.handleEvent({
      type: 'task.timed_out',
      data: {
        taskId: task().id,
        message: {
          id: 'timeout-001',
          role: 'assistant',
          type: 'error',
          content: '任务执行超时，请重新提交。',
          createdAt: new Date().toISOString(),
        },
        taskPatch: { id: task().id, status: 'timed_out', message: '任务执行超时' },
      },
    })

    const response = store.messages.find((message) => message.type === 'response')
    expect(response?.payload).toMatchObject({ status: 'failed', error: '任务执行超时，请重新提交。' })
    expect(store.currentTask?.status).toBe('timed_out')
  })

  it('replaces a text-only workflow plan when the executable definition arrives', () => {
    const store = useCopilotStore()
    const taskId = task().id
    store.handleEvent({ type: 'task.start', data: { task: { ...task(), type: 'workflow' } } })
    store.handleEvent({
      type: 'planner.result',
      data: {
        taskId,
        message: {
          id: 'plan-text',
          role: 'assistant',
          type: 'workflow_plan',
          payload: {
            title: '文字计划',
            definitionStatus: 'pending',
            steps: [{ index: 1, label: '等待图层', detail: '待补充' }],
            estimatedTime: '待定',
          },
          createdAt: new Date().toISOString(),
        },
      },
    } as unknown as CopilotEvent)
    store.handleEvent({
      type: 'workflow.generated',
      data: {
        taskId,
        message: {
          id: 'plan-real',
          role: 'assistant',
          type: 'workflow_plan',
          payload: {
            title: '真实工作流',
            definitionStatus: 'ready',
            steps: [{ index: 1, label: '缓冲区', detail: '真实节点' }],
            estimatedTime: '2 分钟',
          },
          createdAt: new Date().toISOString(),
        },
      },
    } as unknown as CopilotEvent)

    const response = store.messages.find((message) => message.type === 'response')
    expect(response?.payload && 'sections' in response.payload ? response.payload.sections : []).toHaveLength(1)
    expect(response?.payload && 'sections' in response.payload ? response.payload.sections[0] : null).toMatchObject({
      type: 'workflow_plan',
      payload: { definitionStatus: 'ready' },
    })
  })
})
