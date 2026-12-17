const API_URL = import.meta.env.VITE_API_URL

export interface Source {
    section: string
    text: string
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