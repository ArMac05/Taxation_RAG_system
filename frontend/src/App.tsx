import { useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import { ApiError, askQuestion } from './api'
import { Composer } from './Composer'
import { addEntry, loadHistory, onHistoryChange, saveHistory } from './history'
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
      return `Questions must be ${MIN_LENGTH} to ${MAX_LENGTH} characters long.`
    }
    if (error.status === 502) {
      return "The AI service couldn't answer just now. Please try again."
    }
  }
  // fetch throws a TypeError when it gets no usable response
  if (error instanceof TypeError) {
    return "Can't reach the server. Check that the backend is running."
  }
  return 'Something went wrong. Please try again.'
}

function App() {
  const [entries, setEntries] = useState(loadHistory)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState<string | null>(null) // the question being answered
  const [error, setError] = useState<string | null>(null)
  const [sidebarOpen, setSidebarOpen] = useState(wideScreen.matches)
  const [sourcesOpen, setSourcesOpen] = useState(wideScreen.matches)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  const selected = entries.find((entry) => entry.id === selectedId)
  const shownQuestion = selected?.question ?? pending

  function closePanels() {
    setSidebarOpen(false)
    setSourcesOpen(false)
  }

  useEffect(() => saveHistory(entries), [entries])
  useEffect(() => onHistoryChange(() => setEntries(loadHistory())), [])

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
    setError(null)
    if (!wideScreen.matches) closePanels()
    if (id === null) inputRef.current?.focus()
  }

  async function handleAsk() {
    const question = draft.trim()
    setPending(question)
    setSelectedId(null)
    setDraft('')
    setError(null)

    try {
      const result = await askQuestion(question)
      const id = Date.now()
      setEntries((current) => addEntry(current, { id, question, result }))
      // Stay put if they opened another question while waiting
      setSelectedId((current) => current ?? id)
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
        <Sidebar entries={entries} selectedId={selected?.id ?? null} onSelect={handleSelect} />
      )}

      <main className="main">
        <header className="title-bar">
          <button
            type="button"
            className="icon-button"
            aria-label="Question history"
            title="Question history"
            aria-expanded={sidebarOpen}
            onClick={() => setSidebarOpen(!sidebarOpen)}
          >
            <Icon name="sidebar" />
          </button>
          <h1 title={shownQuestion ?? undefined}>{shownQuestion ?? 'New question'}</h1>
          {selected && (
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

        {/* The key resets the scroll position when the question changes */}
        <div className="content" key={selected?.id ?? 'new'}>
          {shownQuestion ? (
            <div className="column">
              <p className="question">{shownQuestion}</p>
              {selected ? (
                <div className="answer">
                  <Markdown>{nameSections(selected.result.answer)}</Markdown>
                </div>
              ) : (
                <p role="status">Searching IRS publications…</p>
              )}
            </div>
          ) : (
            <div className="start">
              <h2>What's your tax question?</h2>
              <p>Answers come from IRS publications.</p>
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
          <Composer
            value={draft}
            minLength={MIN_LENGTH}
            maxLength={MAX_LENGTH}
            busy={pending !== null}
            inputRef={inputRef}
            onChange={setDraft}
            onSubmit={handleAsk}
          />
          <p className="disclaimer">
            General information, not tax advice. AI answers can be wrong, so check{' '}
            <a href="https://www.irs.gov/forms-instructions">the IRS publications</a>.
          </p>
        </div>
      </main>

      {selected && sourcesOpen && (
        <SourcesPanel key={selected.id} sources={selected.result.sources} />
      )}

      {(sidebarOpen || (selected && sourcesOpen)) && (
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
