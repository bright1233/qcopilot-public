// @vitest-environment jsdom

import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import VirtualList from './VirtualList.vue'

describe('VirtualList', () => {
  it('renders only the viewport window plus overscan for large collections', () => {
    const wrapper = mount(VirtualList, {
      props: { itemCount: 1_000, itemHeight: 40, overscan: 2 },
      slots: { default: ({ index }: { index: number }) => `Item ${index}` },
    })

    const rendered = wrapper.findAll('[role="listitem"]')
    expect(rendered.length).toBeLessThan(30)
    expect(rendered.length).toBeGreaterThan(0)
    expect(wrapper.find('.virtual-list-content').attributes('style')).toContain('height: 40000px')
  })

  it('moves the rendered window when the user scrolls', async () => {
    const wrapper = mount(VirtualList, {
      props: { itemCount: 1_000, itemHeight: 40, overscan: 0 },
      slots: { default: ({ index }: { index: number }) => `Item ${index}` },
    })
    const viewport = wrapper.get('.virtual-list')
    Object.defineProperty(viewport.element, 'scrollTop', { configurable: true, value: 400 })

    await viewport.trigger('scroll')

    expect(wrapper.find('[role="listitem"]').text()).toBe('Item 10')
  })
})
