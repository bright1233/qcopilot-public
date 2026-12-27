// @vitest-environment jsdom

import { describe, expect, it } from 'vitest'
import { sendCopilotMock } from './copilot.service'

describe('copilot workflow planning service', () => {
  it('returns a structured workflow plan for workflow intent', async () => {
    const response = await sendCopilotMock('workflow', '请规划一个断层缓冲区工作流')
    const planMessage = response.messages.find((message) => message.type === 'workflow_plan')

    expect(planMessage?.payload).toMatchObject({
      title: expect.any(String),
      estimatedTime: expect.any(String),
      steps: expect.arrayContaining([expect.objectContaining({ label: expect.any(String), detail: expect.any(String) })]),
    })
  })
})
