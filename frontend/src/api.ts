const API_URL = import.meta.env.VITE_API_URL

// Matches Source in backend/ask.py. The metadata fields are optional because
// answers saved in history before multi-publication search only have
// `section` (a Publication 17 file name like "pub-17_chap_2.xhtml") and `text`.
export interface Source {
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

export async function askQuestion(question: string): Promise<AskResponse> {
  // 1. fetch `${API_URL}/ask` with:
  //      - method POST
  //      - a Content-Type header of application/json
  //      - a body containing { question } as a JSON string
  // 2. if the response isn't ok, throw an Error that includes the status
  // 3. return the parsed JSON

  const response = await fetch(`${API_URL}/ask`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json'},
    body: JSON.stringify({ question }),
  })

  if (!response.ok) {
    throw new ApiError(response.status);
  }

  return response.json()
}