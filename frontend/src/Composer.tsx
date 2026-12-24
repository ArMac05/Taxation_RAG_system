import { type FormEvent, type KeyboardEvent, type RefObject, useLayoutEffect } from 'react'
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

// One line of text sits beside the send button; more than one goes above it (see
// data-tall in App.css). The text is wider when it's above, so always measure it
// beside the button. Otherwise a message that only just fits would flip back and forth.
function arrange(box: HTMLTextAreaElement) {
  const form = box.form
  if (!form) return
  const scrolledTo = box.scrollTop
  delete form.dataset.tall
  const { lineHeight, paddingTop, paddingBottom } = getComputedStyle(box)
  const textHeight = box.scrollHeight - parseFloat(paddingTop) - parseFloat(paddingBottom)
  if (box.value !== '' && textHeight > parseFloat(lineHeight) * 1.5) form.dataset.tall = ''
  // Browsers scroll just far enough to show the last line, which leaves the scroll
  // bar short of the end. When typing at the end, go all the way.
  const atEnd = box.selectionEnd === box.value.length
  box.scrollTop = atEnd ? box.scrollHeight : scrolledTo
}

// Returns a cleanup function
function onWidthChange(element: HTMLElement, callback: () => void): () => void {
  let width = element.clientWidth
  const observer = new ResizeObserver(() => {
    if (element.clientWidth === width) return
    width = element.clientWidth
    callback()
  })
  observer.observe(element)
  return () => observer.disconnect()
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
  useLayoutEffect(() => {
    const box = inputRef.current
    if (!box?.form) return
    arrange(box)
    // The text can also need more lines because the window got narrower
    return onWidthChange(box.form, () => arrange(box))
  }, [value, inputRef])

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
        rows={1}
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
