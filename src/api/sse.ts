export interface SseFrame {
  event: string
  data: string
  id?: string
  retry?: number
}

export interface SseReadOptions {
  signal?: AbortSignal
  idleTimeoutMs?: number
}

/** Parse one Server-Sent Events frame without coupling it to a domain. */
export function parseSseFrame(frame: string): SseFrame | null {
  let event = 'message'
  let id: string | undefined
  let retry: number | undefined
  const data: string[] = []

  for (const line of frame.split(/\r?\n/u)) {
    if (!line || line.startsWith(':')) continue
    const separator = line.indexOf(':')
    const field = separator < 0 ? line : line.slice(0, separator)
    const value = (separator < 0 ? '' : line.slice(separator + 1)).replace(/^\s/u, '')
    if (field === 'event') event = value || 'message'
    else if (field === 'data') data.push(value)
    else if (field === 'id') id = value
    else if (field === 'retry' && /^\d+$/u.test(value)) retry = Number(value)
  }

  if (data.length === 0) return null
  return { event, data: data.join('\n'), ...(id ? { id } : {}), ...(retry !== undefined ? { retry } : {}) }
}

const readWithTimeout = async (
  reader: ReadableStreamDefaultReader<Uint8Array>,
  timeoutMs: number,
  signal?: AbortSignal,
): Promise<ReadableStreamReadResult<Uint8Array>> => {
  let timer: ReturnType<typeof setTimeout> | undefined
  const abort = new Promise<ReadableStreamReadResult<Uint8Array>>((_, reject) => {
    if (!signal) return
    if (signal.aborted) {
      reject(new DOMException('The operation was aborted.', 'AbortError'))
      return
    }
    signal.addEventListener('abort', () => reject(new DOMException('The operation was aborted.', 'AbortError')), { once: true })
  })
  const timeout = new Promise<ReadableStreamReadResult<Uint8Array>>((_, reject) => {
    timer = setTimeout(() => reject(new Error('sse_stream_timeout')), timeoutMs)
  })
  try {
    return await Promise.race([reader.read(), abort, timeout])
  } finally {
    if (timer) clearTimeout(timer)
  }
}

/**
 * Read a fetch Response as domain-neutral SSE frames.
 *
 * The caller owns reconnect policy and cursor advancement; this helper only
 * handles framing, idle timeout, cancellation and UTF-8 decoding.
 */
export async function* readSse(response: Response, options: SseReadOptions = {}): AsyncGenerator<SseFrame> {
  if (!response.ok || !response.body) throw new Error(`SSE request failed: ${response.status}`)
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  const timeoutMs = options.idleTimeoutMs ?? 30_000
  let buffer = ''
  try {
    while (true) {
      const { value, done } = await readWithTimeout(reader, timeoutMs, options.signal)
      if (done) {
        buffer += decoder.decode()
        break
      }
      buffer += decoder.decode(value, { stream: true })
      const frames = buffer.split(/\r?\n\r?\n/u)
      buffer = frames.pop() ?? ''
      for (const frame of frames) {
        const parsed = parseSseFrame(frame)
        if (parsed) yield parsed
      }
    }
    const tail = parseSseFrame(buffer)
    if (tail) yield tail
  } catch (error) {
    await reader.cancel().catch(() => undefined)
    throw error
  } finally {
    reader.releaseLock()
  }
}
