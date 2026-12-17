import type { AskResponse } from './api'

const STORAGE_KEY = 'question-history'
const MAX_ENTRIES = 50

export interface HistoryEntry {
  id: number // the time it was answered, in milliseconds
  question: string
  result: AskResponse
}

function isHistoryEntry(value: unknown): value is HistoryEntry {
  const entry = value as HistoryEntry | null
  return (
    typeof entry?.id === 'number' &&
    typeof entry.question === 'string' &&
    typeof entry.result?.answer === 'string' &&
    Array.isArray(entry.result.sources)
  )
}

export function loadHistory(): HistoryEntry[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '[]')
    return Array.isArray(saved) ? saved.filter(isHistoryEntry) : []
  } catch {
    return []
  }
}

export function saveHistory(entries: HistoryEntry[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(entries))
  } catch {
    // Storage can be full or blocked; history still works until the page closes
  }
}

// Newest first, dropping the oldest past the limit
export function addEntry(entries: HistoryEntry[], entry: HistoryEntry): HistoryEntry[] {
  return [entry, ...entries].slice(0, MAX_ENTRIES)
}

// Runs the callback when another tab changes the history. Returns a cleanup function.
export function onHistoryChange(callback: () => void): () => void {
  function handleStorage(event: StorageEvent) {
    if (event.key === STORAGE_KEY || event.key === null) callback()
  }
  window.addEventListener('storage', handleStorage)
  return () => window.removeEventListener('storage', handleStorage)
}
