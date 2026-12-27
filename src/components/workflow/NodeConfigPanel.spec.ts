// @vitest-environment jsdom

import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { Node } from '@vue-flow/core'
import NodeConfigPanel from './NodeConfigPanel.vue'
import type { WorkflowNodeData } from '@/types'

const InputStub = {
  props: ['value', 'placeholder'],
  emits: ['update:value'],
  template: '<input :value="value" :placeholder="placeholder" @input="$emit(\'update:value\', $event.target.value)" />',
}
const SwitchStub = {
  props: ['checked'],
  emits: ['change'],
  template: '<button class="switch-stub" type="button" @click="$emit(\'change\', !checked)">{{ checked }}</button>',
}
const ButtonStub = {
  props: ['disabled'],
  emits: ['click'],
  template: '<button type="button" :disabled="disabled" @click="$emit(\'click\')"><slot /></button>',
}
const passthrough = { template: '<div><slot /></div>' }
const stubs = {
  'a-input': InputStub,
  'a-input-number': InputStub,
  'a-select': InputStub,
  'a-switch': SwitchStub,
  'a-button': ButtonStub,
  'a-tabs': passthrough,
  'a-tab-pane': passthrough,
}

const createNode = (): Node<WorkflowNodeData> => ({
  id: 'buffer-node',
  type: 'default',
  position: { x: 10, y: 20 },
  data: {
    tool: 'vector.buffer',
    label: '缓冲分析',
    category: '空间分析',
    params: { distance: 10, dissolve: false },
    outputPorts: [
      {
        name: 'output',
        dataType: 'AnyVector',
        required: true,
        description: '缓冲结果图层',
      },
    ],
  },
})

describe('NodeConfigPanel', () => {
  it('keeps edits local until save and cancel restores the node snapshot', async () => {
    const wrapper = mount(NodeConfigPanel, {
      props: { node: createNode(), defaultOutput: true },
      global: { stubs },
    })
    const nameInput = wrapper.findAll('input')[0]!

    await nameInput.setValue('临时名称')
    expect(wrapper.emitted('update')).toBeUndefined()

    const cancel = wrapper.findAll('button').find((button) => button.text().includes('取消'))!
    await cancel.trigger('click')
    expect((wrapper.findAll('input')[0]!.element as HTMLInputElement).value).toBe('缓冲分析')
    expect(wrapper.emitted('update')).toBeUndefined()

    await wrapper.findAll('input')[0]!.setValue('正式名称')
    const save = wrapper.findAll('button').find((button) => button.text().includes('保存配置'))!
    await save.trigger('click')

    const saved = wrapper.emitted('update')?.[0]?.[0] as Node<WorkflowNodeData>
    expect(saved.data?.label).toBe('正式名称')
    expect(saved.data?.params.distance).toBe(10)
  })

  it('renders contract outputs and persists alias and exposure settings', async () => {
    const wrapper = mount(NodeConfigPanel, {
      props: { node: createNode(), defaultOutput: false },
      global: { stubs },
    })

    expect(wrapper.text()).toContain('AnyVector')
    expect(wrapper.text()).toContain('缓冲结果图层')
    const aliasInput = wrapper.find('input[placeholder="buffer-node_output"]')
    await aliasInput.setValue('buffer_result')
    const outputSwitch = wrapper.findAll('.switch-stub').at(-1)!
    await outputSwitch.trigger('click')
    const save = wrapper.findAll('button').find((button) => button.text().includes('保存配置'))!
    await save.trigger('click')

    const saved = wrapper.emitted('update')?.[0]?.[0] as Node<WorkflowNodeData>
    expect(saved.data?.outputAliases?.output).toBe('buffer_result')
    expect(saved.data?.workflowOutputPorts).toEqual(['output'])
  })
})
