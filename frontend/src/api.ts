// AWS gives the backend's address with a slash at the end, which the paths below add too
const API_URL = (import.meta.env.VITE_API_URL ?? '').replace(/\/+$/, '')

// On AWS Lambda the backend sleeps when nobody uses it, and takes about 5 seconds to
// start. Called when the page opens, so it's usually ready by the first question.
export async function wakeServer(): Promise<void> {
  try {
    await fetch(`${API_URL}/health`)
  } catch {
    // If it can't be reached, asking a question shows the error
  }
}

// Matches Source in backend/ask.py. The metadata fields are optional because
// answers saved in history before multi-publication search only have
// `section` (a Publication 17 file name like "pub-17_chap_2.xhtml") and `text`.
export interface Source {
    id?: string // chunk ID, e.g. "p501-0042"; sent back with follow-ups
    text: string
    pub_id?: string
    pub_name?: string // e.g. "Pub. 501"
    pub_title?: string // e.g. "Publication 501 (2025), Dependents, Standard Deduction, ..."
    edition?: string // e.g. "2025" or "Rev. December 2025"
    section_path?: string[] // e.g. ["Filing Status", "Head of Household"]
    heading?: string
    url?: string // irs.gov page, with the section's anchor when known
    also_in?: string[] // e.g. ["Pub. 17"]
    section?: string // old answers only
}

export interface AskResponse {
    answer: string
    sources: Source[]
}

// The answer failed after streaming had started (an "error" event, or the
// connection dropped before the "done" event)
export class StreamError extends Error {
    constructor(message: string) {
        super(message)
    }
}

export class ApiError extends Error {
    status: number

    constructor(status: number) {
        super(`Request failed with status ${ status }`)
        this.status = status
    }
}

// One message as /chat expects it (ChatMessage in backend/ask.py)
interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  source_ids?: string[] // earlier questions: the passages found for them
}

// The conversation as /chat and /chat/stream expect it. Earlier questions carry
// their source IDs so the backend sends Claude the same passages again, which
// keeps the request cacheable.
function toMessages(
  turns: { question: string; result: AskResponse }[],
  question: string,
): ChatMessage[] {
  const messages: ChatMessage[] = turns.flatMap(({ question, result }) => {
    // Answers saved before conversations have no source IDs
    const ids = result.sources.flatMap((source) => (source.id ? [source.id] : []))
    return [
      { role: 'user' as const, content: question, ...(ids.length > 0 && { source_ids: ids }) },
      { role: 'assistant' as const, content: result.answer },
    ]
  })
  messages.push({ role: 'user', content: question })
  return messages
}

export interface StreamHandlers {
  onSources: (sources: Source[]) => void // before the answer starts
  onText: (text: string) => void // each new piece of the answer
}

// Sends the conversation so far plus a new question, streaming the answer.
// Resolves with the complete answer from the "done" event, which can differ
// from the streamed text (after a refusal it replaces it).
export async function streamMessage(
  turns: { question: string; result: AskResponse }[],
  question: string,
  handlers: StreamHandlers,
): Promise<AskResponse> {
  const response = await fetch(`${API_URL}/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages: toMessages(turns, question) }),
  })
  // Checks, the rate limit and the search fail before streaming starts
  if (!response.ok || !response.body) {
    throw new ApiError(response.status)
  }

  let sources: Source[] = []
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    // Server-sent events are separated by a blank line
    let end
    while ((end = buffer.indexOf('\n\n')) !== -1) {
      const raw = buffer.slice(0, end)
      buffer = buffer.slice(end + 2)
      const event = raw.match(/^event: (.*)$/m)?.[1]
      const data = raw.match(/^data: (.*)$/m)?.[1]
      if (!event || data === undefined) continue
      const payload = JSON.parse(data)
      if (event === 'sources') {
        sources = payload
        handlers.onSources(sources)
      } else if (event === 'text') {
        handlers.onText(payload)
      } else if (event === 'done') {
        await reader.cancel()
        return { answer: payload.answer, sources }
      } else if (event === 'error') {
        throw new StreamError(payload.message)
      }
    }
  }
  throw new StreamError('The connection closed before the answer finished')
}

// Sends the conversation so far plus a new question, and returns its answer
// without streaming. Kept for scripts and tests; the app streams.
export async function sendMessage(
  turns: { question: string; result: AskResponse }[],
  question: string,
): Promise<AskResponse> {
  const response = await fetch(`${API_URL}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages: toMessages(turns, question) }),
  })

  if (!response.ok) {
    throw new ApiError(response.status)
  }

  return response.json()
}
