// @vitest-environment jsdom

import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ConversationHistoryPanel from './ConversationHistoryPanel.vue'
import type { ConversationSummary } from '@/types'

const conversations: ConversationSummary[] = [
  {
    id: 'conversation-1',
    projectId: 'project-001',
    title: '胶东成矿概率查询',
    mode: 'query',
    status: 'active',
    createdAt: '2026-09-25T08:00:00Z',
    updatedAt: '2026-09-25T08:10:00Z',
    lastMessageAt: '2026-09-25T08:10:00Z',
    messageCount: 4,
  },
  {
    id: 'conversation-2',
    projectId: 'project-001',
    title: '已归档报告',
    mode: 'report',
    status: 'archived',
    createdAt: '2026-09-24T08:00:00Z',
    updatedAt: '2026-09-24T08:10:00Z',
    lastMessageAt: '2026-09-24T08:10:00Z',
    messageCount: 2,
  },
]

describe('ConversationHistoryPanel', () => {
  it('filters conversations and emits selection', async () => {
    const wrapper = mount(ConversationHistoryPanel, {
      props: {
        open: true,
        conversations,
        activeConversationId: 'conversation-1',
        loading: false,
        error: '',
        query: '',
        includeArchived: false,
      },
    })

    expect(wrapper.findAll('.history-item')).toHaveLength(2)
    await wrapper.get('input[type="search"]').setValue('胶东')
    await wrapper.setProps({ query: '胶东' })
    expect(wrapper.findAll('.history-item')).toHaveLength(1)
    await wrapper.get('.history-item').trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual([conversations[0]])
  })

  it('emits archive, rename, scope and create actions', async () => {
    const wrapper = mount(ConversationHistoryPanel, {
      props: {
        open: true,
        conversations,
        activeConversationId: null,
        loading: false,
        error: '',
        query: '',
        includeArchived: false,
      },
    })

    await wrapper.get('.history-item-actions button[title="归档"]').trigger('click')
    expect(wrapper.emitted('archive')?.[0]).toEqual([conversations[0]])
    await wrapper.get('.history-scope-tabs button:last-child').trigger('click')
    expect(wrapper.emitted('scopeChange')?.[0]).toEqual([true, ''])
    await wrapper.get('.history-new-button').trigger('click')
    expect(wrapper.emitted('newConversation')).toHaveLength(1)
  })
})
