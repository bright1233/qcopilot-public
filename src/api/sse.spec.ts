import { describe, expect, it } from 'vitest'

import { parseSseFrame, readSse } from './sse'

describe('SSE transport', () => {
  it('parses event, id, retry and multi-line data fields', () => {
    expect(parseSseFrame(': heartbeat\nid: 42\nevent: task.update\ndata: {"a":\ndata: 1}\nretry: 500')).toEqual({
      event: 'task.update',
      data: '{"a":\n1}',
      id: '42',
      retry: 500,
    })
  })

  it('reads chunk boundaries and flushes the final frame', async () => {
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode('event: one\ndata: first\n\n'))
        controller.enqueue(new TextEncoder().encode('event: two\ndata: second'))
        controller.close()
      },
    })
    const frames: string[] = []
    for await (const frame of readSse(new Response(stream))) frames.push(`${frame.event}:${frame.data}`)
    expect(frames).toEqual(['one:first', 'two:second'])
  })
})
