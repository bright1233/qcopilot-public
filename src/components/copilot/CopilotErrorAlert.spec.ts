import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import CopilotErrorAlert from './CopilotErrorAlert.vue'

describe('CopilotErrorAlert', () => {
  it('exposes retry and clear actions with optional detail', async () => {
    const wrapper = mount(CopilotErrorAlert, {
      props: { message: '加载失败', detail: '网络不可用' },
      global: {
        stubs: {
          'a-alert': {
            emits: ['close'],
            template: '<section @click="$emit(\'close\')"><slot name="description"/><slot name="action"/></section>',
          },
          'a-button': { template: '<button @click.stop="$emit(\'click\')"><slot /></button>', emits: ['click'] },
        },
      },
    })

    expect(wrapper.text()).toContain('网络不可用')
    await wrapper.find('button').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
    await wrapper.find('section').trigger('click')
    expect(wrapper.emitted('clear')).toHaveLength(1)
  })
})
