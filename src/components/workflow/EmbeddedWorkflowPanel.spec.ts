// @vitest-environment jsdom

import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import EmbeddedWorkflowPanel from './EmbeddedWorkflowPanel.vue'
import { useWorkflowWorkbenchStore } from '@/stores/workflowWorkbench'

vi.mock('@/api/client', () => ({
  isApiMode: () => false,
}))

vi.mock('@/services/workflow.service', () => ({
  getWorkflowNodeLibrary: vi.fn(async () => []),
}))

const NodePaletteStub = { template: '<div class="node-palette-stub" />' }
const WorkflowCanvasStub = { template: '<div class="workflow-canvas-stub" />' }
const NodeConfigPanelStub = { template: '<div class="node-config-stub" />' }
const WorkflowContextMenuStub = { template: '<div class="context-menu-stub" />' }

const stubs = {
  NodePalette: NodePaletteStub,
  WorkflowCanvas: WorkflowCanvasStub,
  NodeConfigPanel: NodeConfigPanelStub,
  WorkflowContextMenu: WorkflowContextMenuStub,
}

describe('EmbeddedWorkflowPanel', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('exposes the main workbench actions and reflects dirty state', async () => {
    const wrapper = mount(EmbeddedWorkflowPanel, {
      props: { projectId: 'project-001' },
      global: { stubs },
    })
    await flushPromises()

    const store = useWorkflowWorkbenchStore()
    expect(wrapper.find('.node-palette-stub').exists()).toBe(true)
    expect(wrapper.find('.workflow-canvas-stub').exists()).toBe(true)
    expect(wrapper.get('button[title="保存版本"]').attributes('disabled')).toBeDefined()

    store.name = '已修改工作流'
    store.markDirty()
    await wrapper.vm.$nextTick()

    expect(wrapper.text()).toContain('未保存修改')
    expect(wrapper.find('button[title="关闭"]').exists()).toBe(true)
    await wrapper.get('button[title="全屏编辑"]').trigger('click')
    await wrapper.get('button[title="关闭"]').trigger('click')
    expect(wrapper.emitted('fullscreen')).toHaveLength(1)
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
})
