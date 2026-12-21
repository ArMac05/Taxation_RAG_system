const API_URL = import.meta.env.VITE_API_URL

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

// Sends the conversation so far plus a new question, and returns its answer.
// Earlier questions carry their source IDs so the backend sends Claude the
// same passages again, which keeps the request cacheable.
export async function sendMessage(
  turns: { question: string; result: AskResponse }[],
  question: string,
): Promise<AskResponse> {
  const messages: ChatMessage[] = turns.flatMap(({ question, result }) => {
    // Answers saved before conversations have no source IDs
    const ids = result.sources.flatMap((source) => (source.id ? [source.id] : []))
    return [
      { role: 'user' as const, content: question, ...(ids.length > 0 && { source_ids: ids }) },
      { role: 'assistant' as const, content: result.answer },
    ]
  })
  messages.push({ role: 'user', content: question })

  const response = await fetch(`${API_URL}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages }),
  })

  if (!response.ok) {
    throw new ApiError(response.status)
  }

  return response.json()
}
