import { vi } from 'vitest'
import type { Source } from '../api'

interface SentMessage {
  role: string
  content: string
  source_ids?: string[]
}

// Stands in for the backend: it records what the website sends, and answers with the
// same events as /chat/stream. Each test decides when each event arrives.
export function fakeServer() {
  const requests: SentMessage[][] = []
  let stream: ReadableStreamDefaultController<Uint8Array>
  let failWith: number | null = null

  vi.stubGlobal('fetch', async (_url: string, options: { body: string }) => {
    requests.push(JSON.parse(options.body).messages)
    if (failWith !== null) return new Response('{}', { status: failWith })
    const body = new ReadableStream<Uint8Array>({ start: (controller) => void (stream = controller) })
    return new Response(body)
  })

  function send(event: string, data: unknown) {
    const text = `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`
    stream.enqueue(new TextEncoder().encode(text))
  }

  return {
    requests,
    sources: (sources: Source[]) => send('sources', sources),
    text: (text: string) => send('text', text),
    done: (answer: string) => send('done', { answer }),
    error: () => send('error', { message: 'LLM request failed' }),
    dropConnection: () => stream.close(),
    failWith: (status: number) => {
      failWith = status
    },
  }
}
