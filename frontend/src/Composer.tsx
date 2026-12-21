import type { FormEvent, KeyboardEvent, RefObject } from 'react'
import { Icon } from './Icon'

interface ComposerProps {
  value: string
  minLength: number
  maxLength: number
  busy: boolean
  placeholder: string
  inputRef: RefObject<HTMLTextAreaElement | null>
  onChange: (value: string) => void
  onSubmit: () => void
}

export function Composer({
  value,
  minLength,
  maxLength,
  busy,
  placeholder,
  inputRef,
  onChange,
  onSubmit,
}: ComposerProps) {
  const canSubmit = !busy && value.trim().length >= minLength

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (canSubmit) onSubmit()
  }

  // Enter sends and Shift+Enter adds a line. isComposing is true while
  // someone is still choosing characters, for example in Japanese.
  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      event.currentTarget.form?.requestSubmit()
    }
  }

  return (
    <form className={busy ? 'composer busy' : 'composer'} onSubmit={handleSubmit}>
      <textarea
        ref={inputRef}
        rows={2}
        maxLength={maxLength}
        aria-label="Your question"
        placeholder={placeholder}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={handleKeyDown}
      />
      <button type="submit" aria-label="Ask" title="Ask" disabled={!canSubmit}>
        <Icon name="send" />
      </button>
      {busy && (
        <svg className="shimmer" aria-hidden="true">
          <rect pathLength="100" />
        </svg>
      )}
    </form>
  )
}
