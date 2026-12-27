// @vitest-environment jsdom

import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import WorkflowPlanCard from './WorkflowPlanCard.vue'
import type { WorkflowPlanPayload } from '@/types'

const ButtonStub = {
  template: '<button type="button" @click="$emit(\'click\')"><slot /></button>',
  emits: ['click'],
}

const payload: WorkflowPlanPayload = {
  title: '断层缓冲区分析',
  summary: '生成断层附近的分析结果。',
  steps: [
    { index: 1, label: '加载断层', detail: '读取项目中的断层图层' },
    { index: 2, label: '生成缓冲区', detail: '按 2km 生成缓冲区' },
  ],
  estimatedTime: '约 4 分钟',
}

describe('WorkflowPlanCard', () => {
  it('renders the plan and emits the correct action payload', async () => {
    const wrapper = mount(WorkflowPlanCard, {
      props: { payload },
      global: { stubs: { 'a-button': ButtonStub } },
    })

    expect(wrapper.text()).toContain('断层缓冲区分析')
    expect(wrapper.findAll('.plan-step')).toHaveLength(2)

    const buttons = wrapper.findAll('.plan-actions button')
    await buttons[0]!.trigger('click')
    await buttons[1]!.trigger('click')
    await buttons[2]!.trigger('click')

    expect(wrapper.emitted('confirm')).toHaveLength(1)
    expect(wrapper.emitted('view')?.[0]).toEqual([payload])
    expect(wrapper.emitted('cancel')).toHaveLength(1)
  })

  it('uses the execution action only after a real definition is available', async () => {
    const readyPayload: WorkflowPlanPayload = {
      ...payload,
      definitionStatus: 'ready',
      definition: { inputs: [], nodes: [{ id: 'buffer' }], edges: [], outputs: [] },
    }
    const wrapper = mount(WorkflowPlanCard, {
      props: { payload: readyPayload },
      global: { stubs: { 'a-button': ButtonStub } },
    })

    await wrapper.find('.plan-actions button')!.trigger('click')

    expect(wrapper.emitted('execute')?.[0]).toEqual([readyPayload])
    expect(wrapper.emitted('confirm')).toBeUndefined()
  })

  it('lets the user choose an ambiguous published workflow', async () => {
    const ambiguousPayload: WorkflowPlanPayload = {
      ...payload,
      planningStatus: 'ambiguous',
      candidateWorkflows: [
        {
          workflowId: 'workflow_public_1',
          version: 3,
          name: '断层缓冲区模板',
          score: 0.91,
          reasons: ['工具序列匹配'],
          usable: true,
        },
      ],
    }
    const wrapper = mount(WorkflowPlanCard, {
      props: { payload: ambiguousPayload },
      global: { stubs: { 'a-button': ButtonStub } },
    })

    await wrapper.find('.candidate').trigger('click')
    expect(wrapper.emitted('selectCandidate')?.[0]).toEqual(['workflow_public_1'])
  })
})
