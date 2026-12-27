// @vitest-environment jsdom

import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import WorkflowContextMenu from './WorkflowContextMenu.vue'

describe('WorkflowContextMenu', () => {
  it('offers node actions and emits the delete command', async () => {
    const wrapper = mount(WorkflowContextMenu, {
      props: { visible: true, x: 20, y: 20, target: 'node', selectionCount: 1 },
      attachTo: document.body,
    })

    const buttons = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.workflow-context-menu button'))
    expect(buttons.some((button) => button.textContent?.includes('停用节点'))).toBe(true)
    const deleteButton = buttons.find((button) => button.textContent?.includes('删除节点'))
    await deleteButton?.click()

    expect(wrapper.emitted('command')?.[0]).toEqual(['delete'])
    wrapper.unmount()
  })

  it('disables paste when the workflow clipboard is empty', () => {
    const wrapper = mount(WorkflowContextMenu, {
      props: { visible: true, x: 20, y: 20, target: 'pane', canPaste: false },
      attachTo: document.body,
    })

    const paste = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.workflow-context-menu button')).find((button) =>
      button.textContent?.includes('粘贴'),
    )
    expect(paste?.disabled).toBe(true)
    wrapper.unmount()
  })
})
