import type { AskResponse } from './api'

const STORAGE_KEY = 'conversations'
const OLD_STORAGE_KEY = 'question-history' // single questions, before conversations
const MAX_CONVERSATIONS = 50

// Same limit as MAX_MESSAGES in backend/ask.py: 10 questions and 10 answers
export const MAX_TURNS = 10
export const MAX_TITLE_LENGTH = 80

export interface Turn {
  question: string
  result: AskResponse
}

export interface Conversation {
  id: number // when it started, in milliseconds
  updated: number // when the last answer arrived, in milliseconds
  turns: Turn[]
  title?: string // only if it was renamed
}

function isTurn(value: unknown): value is Turn {
  const turn = value as Turn | null
  return (
    typeof turn?.question === 'string' &&
    typeof turn.result?.answer === 'string' &&
    Array.isArray(turn.result.sources)
  )
}

function isConversation(value: unknown): value is Conversation {
  const conversation = value as Conversation | null
  return (
    typeof conversation?.id === 'number' &&
    typeof conversation.updated === 'number' &&
    (conversation.title === undefined || typeof conversation.title === 'string') &&
    Array.isArray(conversation.turns) &&
    conversation.turns.length > 0 &&
    conversation.turns.every(isTurn)
  )
}

// Questions saved before conversations become one-question conversations
function fromOldHistory(): Conversation[] {
  const saved: unknown = JSON.parse(localStorage.getItem(OLD_STORAGE_KEY) ?? '[]')
  if (!Array.isArray(saved)) return []
  return saved
    .map((entry) => ({ id: entry?.id, updated: entry?.id, turns: [entry] }))
    .filter(isConversation)
}

export function loadConversations(): Conversation[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (raw === null) return fromOldHistory()
    const saved: unknown = JSON.parse(raw)
    return Array.isArray(saved) ? saved.filter(isConversation) : []
  } catch {
    return []
  }
}

export function saveConversations(conversations: Conversation[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(conversations))
  } catch {
    // Storage can be full or blocked; conversations still work until the page closes
  }
}

export function conversationTitle(conversation: Conversation): string {
  return conversation.title ?? conversation.turns[0].question
}

// An empty name goes back to the first question
export function renameConversation(
  conversations: Conversation[],
  id: number,
  name: string,
): Conversation[] {
  const title = name.trim().slice(0, MAX_TITLE_LENGTH) || undefined
  return conversations.map((c) => (c.id === id ? { ...c, title } : c))
}

export function deleteConversation(conversations: Conversation[], id: number): Conversation[] {
  return conversations.filter((c) => c.id !== id)
}

// Chats from before conversations also exist in the old storage, kept as a backup.
// Without this, a deleted one would still be saved on the device.
export function forgetOldEntry(id: number): void {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(OLD_STORAGE_KEY) ?? '[]')
    if (!Array.isArray(saved)) return
    const kept = saved.filter((entry) => entry?.id !== id)
    if (kept.length === 0) localStorage.removeItem(OLD_STORAGE_KEY)
    else if (kept.length < saved.length) localStorage.setItem(OLD_STORAGE_KEY, JSON.stringify(kept))
  } catch {
    // Storage is blocked or unreadable, so there's nothing to forget
  }
}

// Adds a turn to a conversation, or starts one, and moves it to the top.
// Drops the oldest conversations past the limit.
export function addTurn(
  conversations: Conversation[],
  conversationId: number,
  turn: Turn,
): Conversation[] {
  const now = Date.now()
  const existing = conversations.find((c) => c.id === conversationId)
  const updated: Conversation = existing
    ? { ...existing, updated: now, turns: [...existing.turns, turn] }
    : { id: conversationId, updated: now, turns: [turn] }
  const others = conversations.filter((c) => c.id !== conversationId)
  return [updated, ...others].slice(0, MAX_CONVERSATIONS)
}

// Runs the callback when another tab changes the conversations. Returns a cleanup function.
export function onConversationsChange(callback: () => void): () => void {
  function handleStorage(event: StorageEvent) {
    if (event.key === STORAGE_KEY || event.key === null) callback()
  }
  window.addEventListener('storage', handleStorage)
  return () => window.removeEventListener('storage', handleStorage)
}
