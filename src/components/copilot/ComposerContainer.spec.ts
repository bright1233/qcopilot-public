import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ComposerContainer from './ComposerContainer.vue'

const ChatComposerStub = {
  props: ['disabled'],
  emits: ['send', 'stop'],
  template:
    '<div><button class="send" @click="$emit(\'send\', \'问题\')">send</button><button class="stop" @click="$emit(\'stop\')">stop</button><slot name="tools" /></div>',
}

const ModeSelectorStub = {
  template: '<span class="mode-selector">mode</span>',
}

describe('ComposerContainer', () => {
  it('forwards send and stop events while rendering tools', async () => {
    const wrapper = mount(ComposerContainer, {
      props: { disabled: false },
      global: { stubs: { ChatComposer: ChatComposerStub, ModeSelector: ModeSelectorStub } },
    })

    expect(wrapper.find('.mode-selector').exists()).toBe(true)
    await wrapper.find('.send').trigger('click')
    await wrapper.find('.stop').trigger('click')

    expect(wrapper.emitted('send')).toEqual([['问题']])
    expect(wrapper.emitted('stop')).toHaveLength(1)
  })
})
