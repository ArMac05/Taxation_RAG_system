import { useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import { ApiError, StreamError, streamMessage, type Source } from './api'
import { Composer } from './Composer'
import { CopyButton } from './CopyButton'
import {
  addTurn,
  conversationTitle,
  deleteConversation,
  forgetOldEntry,
  loadConversations,
  MAX_TURNS,
  onConversationsChange,
  renameConversation,
  saveConversations,
} from './history'
import { Icon } from './Icon'
import { nameSections } from './sections'
import { Sidebar } from './Sidebar'
import { SourcesPanel } from './SourcesPanel'
import { ThemeToggle } from './ThemeToggle'
import './App.css'

// Same limits as AskRequest in backend/api.py
const MIN_LENGTH = 3
const MAX_LENGTH = 500

// Below this width the side panels slide over the page. Keep in step with App.css.
const wideScreen = window.matchMedia('(min-width: 900px)')

const EXAMPLE_QUESTIONS = [
  'What filing status options do I have?',
  'How much is the standard deduction for a single person for 2025?',
  "What's the penalty if I file my return late?",
]

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 422) {
      return `Questions must be ${MIN_LENGTH} to ${MAX_LENGTH} characters long. If this keeps happening, start a new chat.`
    }
    if (error.status === 429) {
      return "You've sent a lot of messages. Please wait a minute and try again."
    }
    if (error.status === 502) {
      return "The AI service couldn't answer just now. Please try again."
    }
  }
  // fetch throws a TypeError when it gets no usable response
  if (error instanceof StreamError) {
    return 'The answer was interrupted. Please try again.'
  }
  if (error instanceof TypeError) {
    return "Can't reach the server. Check that the backend is running."
  }
  return 'Something went wrong. Please try again.'
}

// A new conversation's ID is the time it started
function newConversationId(): number {
  return Date.now()
}

// The question being answered, and the conversation it belongs to (null: a new one).
// Sources and the answer fill in as they stream.
interface Pending {
  conversationId: number | null
  question: string
  sources: Source[] | null
  answer: string
}

function App() {
  const [conversations, setConversations] = useState(loadConversations)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [sourcesTurn, setSourcesTurn] = useState<number | null>(null) // null: the latest answer
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState<Pending | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sidebarOpen, setSidebarOpen] = useState(wideScreen.matches)
  const [sourcesOpen, setSourcesOpen] = useState(wideScreen.matches)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const endRef = useRef<HTMLDivElement>(null)

  const selected = conversations.find((conversation) => conversation.id === selectedId)
  const turns = selected?.turns ?? []
  const pendingHere = pending !== null && pending.conversationId === (selected?.id ?? null)
  const full = turns.length >= MAX_TURNS
  const title = selected ? conversationTitle(selected) : (pendingHere ? pending.question : null)
  // While an answer streams, its sources show unless an earlier answer's were picked
  const streamingSources = pendingHere && sourcesTurn === null ? pending.sources : null
  const sourcesIndex = streamingSources ? turns.length : (sourcesTurn ?? turns.length - 1)
  const latestSources = streamingSources ?? turns[sourcesIndex]?.result.sources
  const shownSources = latestSources && latestSources.length > 0 ? latestSources : null
  const shownTurnCount = turns.length + (streamingSources ? 1 : 0)

  function closePanels() {
    setSidebarOpen(false)
    setSourcesOpen(false)
  }

  useEffect(() => saveConversations(conversations), [conversations])
  useEffect(() => onConversationsChange(() => setConversations(loadConversations())), [])

  // Keep the newest question or answer in view, also while the answer streams
  const streamedLength = pendingHere ? pending.answer.length : 0
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'end' })
  }, [turns.length, pendingHere, streamedLength])

  useEffect(() => {
    function handleWidthChange() {
      setSidebarOpen(wideScreen.matches)
      setSourcesOpen(wideScreen.matches)
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape' && !wideScreen.matches) closePanels()
    }
    wideScreen.addEventListener('change', handleWidthChange)
    window.addEventListener('keydown', handleKeyDown)
    return () => {
      wideScreen.removeEventListener('change', handleWidthChange)
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [])

  function handleSelect(id: number | null) {
    setSelectedId(id)
    setSourcesTurn(null)
    setError(null)
    if (!wideScreen.matches) closePanels()
    if (id === null) inputRef.current?.focus()
  }

  function handleDelete(id: number) {
    setConversations((current) => deleteConversation(current, id))
    forgetOldEntry(id)
    if (id !== selectedId) return
    setSelectedId(null)
    setSourcesTurn(null)
    setError(null)
  }

  function showSources(index: number) {
    setSourcesTurn(index)
    setSourcesOpen(true)
  }

  async function handleAsk() {
    const question = draft.trim()
    const conversation = selected && !full ? selected : null
    const conversationId = conversation?.id ?? newConversationId()
    setPending({ conversationId: conversation?.id ?? null, question, sources: null, answer: '' })
    setSourcesTurn(null)
    setDraft('')
    setError(null)

    try {
      const result = await streamMessage(conversation?.turns ?? [], question, {
        onSources: (sources) => setPending((current) => current && { ...current, sources }),
        onText: (text) =>
          setPending((current) => current && { ...current, answer: current.answer + text }),
      })
      setConversations((current) => addTurn(current, conversationId, { question, result }))
      setSourcesTurn(null) // show the new answer's sources
      // A new chat opens when answered, unless they've opened another chat meanwhile
      setSelectedId((current) => current ?? conversationId)
    } catch (err) {
      setError(getErrorMessage(err))
      // Give the question back, unless they've started typing a new one
      setDraft((current) => current || question)
    } finally {
      setPending(null)
    }
  }

  return (
    <div className="app">
      {sidebarOpen && (
        <Sidebar
          conversations={conversations}
          selectedId={selected?.id ?? null}
          busyId={pending?.conversationId ?? null}
          onSelect={handleSelect}
          onRename={(id, title) =>
            setConversations((current) => renameConversation(current, id, title))
          }
          onDelete={handleDelete}
        />
      )}

      <main className="main">
        <header className="title-bar">
          <button
            type="button"
            className="icon-button"
            aria-label="Chat history"
            title="Chat history"
            aria-expanded={sidebarOpen}
            onClick={() => setSidebarOpen(!sidebarOpen)}
          >
            <Icon name="sidebar" />
          </button>
          <h1 title={title ?? undefined}>{title ?? 'New chat'}</h1>
          {shownSources && (
            <button
              type="button"
              className="text-button"
              aria-expanded={sourcesOpen}
              onClick={() => setSourcesOpen(!sourcesOpen)}
            >
              Sources
            </button>
          )}
          <ThemeToggle />
        </header>

        {/* The key resets the scroll position when the chat changes */}
        <div className="content" key={selected?.id ?? 'new'}>
          {turns.length > 0 || pendingHere ? (
            <div className="column">
              {turns.map((turn, index) => (
                <section className="turn" key={index} aria-label={`Question ${index + 1}`}>
                  <p className="question">{turn.question}</p>
                  <div className="answer">
                    <Markdown>{nameSections(turn.result.answer)}</Markdown>
                  </div>
                  <CopyButton />
                  {turn.result.sources.length > 0 && (
                    <button
                      type="button"
                      className={
                        sourcesOpen && index === sourcesIndex
                          ? 'text-button turn-sources current'
                          : 'text-button turn-sources'
                      }
                      onClick={() => showSources(index)}
                    >
                      Sources for this answer ({turn.result.sources.length})
                    </button>
                  )}
                </section>
              ))}
              {pendingHere && (
                <section className="turn" aria-label="New question" aria-busy="true">
                  <p className="question">{pending.question}</p>
                  {pending.answer ? (
                    <div className="answer">
                      <Markdown>{pending.answer}</Markdown>
                    </div>
                  ) : (
                    <p role="status">
                      {pending.sources ? 'Writing the answer…' : 'Searching IRS publications…'}
                    </p>
                  )}
                </section>
              )}
              <div ref={endRef} />
            </div>
          ) : (
            <div className="start">
              <h2>What's your tax question?</h2>
              <p>Answers come from IRS publications. Ask follow-up questions in the same chat.</p>
              {EXAMPLE_QUESTIONS.map((example) => (
                <button
                  key={example}
                  type="button"
                  onClick={() => {
                    setDraft(example)
                    inputRef.current?.focus()
                  }}
                >
                  {example}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="column">
          {error && <p className="error" role="alert">{error}</p>}
          {full ? (
            <div className="chat-full" role="status">
              <p>This chat has reached its limit of {MAX_TURNS} questions.</p>
              <button type="button" className="start-new-chat" onClick={() => handleSelect(null)}>
                <Icon name="plus" />
                Start a new chat
              </button>
            </div>
          ) : (
            <Composer
              value={draft}
              minLength={MIN_LENGTH}
              maxLength={MAX_LENGTH}
              busy={pending !== null}
              placeholder={turns.length > 0 ? 'Ask a follow-up question' : 'Ask about US federal income tax'}
              inputRef={inputRef}
              onChange={setDraft}
              onSubmit={handleAsk}
            />
          )}
          <p className="disclaimer">
            General information, not tax advice. AI answers can be wrong, so check{' '}
            <a href="https://www.irs.gov/forms-instructions">the IRS publications</a>.
          </p>
        </div>
      </main>

      {shownSources && sourcesOpen && (
        <SourcesPanel
          key={`${selected?.id}-${sourcesIndex}`}
          sources={shownSources}
          label={
            shownTurnCount > 1 ? `Answer ${sourcesIndex + 1} of ${shownTurnCount}` : undefined
          }
        />
      )}

      {(sidebarOpen || (shownSources && sourcesOpen)) && (
        <button
          type="button"
          className="backdrop"
          aria-label="Close panel"
          onClick={closePanels}
        />
      )}
    </div>
  )
}

export default App
