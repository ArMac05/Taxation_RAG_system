import { type KeyboardEvent, useEffect, useRef, useState } from 'react'
import { type Conversation, conversationTitle, MAX_TITLE_LENGTH } from './history'
import { Icon } from './Icon'

interface ChatRowProps {
  conversation: Conversation
  selected: boolean
  busy: boolean // it's being answered, so it can't be deleted yet
  onSelect: () => void
  onRename: (title: string) => void
  onDelete: () => void
}

// One chat in the sidebar: its title, or a rename box, or a delete confirmation
export function ChatRow({
  conversation,
  selected,
  busy,
  onSelect,
  onRename,
  onDelete,
}: ChatRowProps) {
  const [mode, setMode] = useState<'title' | 'rename' | 'delete'>('title')
  const [name, setName] = useState('')
  const titleRef = useRef<HTMLButtonElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)
  const title = conversationTitle(conversation)
  const startingName = title.slice(0, MAX_TITLE_LENGTH) // a question can be longer

  // Move the keyboard to the box or button that just appeared
  useEffect(() => {
    if (mode === 'rename') inputRef.current?.select()
    if (mode === 'delete') cancelRef.current?.focus()
  }, [mode])

  function backToTitle() {
    setMode('title')
    // The title button exists again only after this update
    requestAnimationFrame(() => titleRef.current?.focus())
  }

  function saveName() {
    if (name !== startingName) onRename(name)
    backToTitle()
  }

  // Stop here, or Escape would also close the sidebar on narrow screens
  function handleKeyDown(event: KeyboardEvent) {
    if (event.key !== 'Escape') return
    event.stopPropagation()
    backToTitle()
  }

  if (mode === 'rename') {
    return (
      <li>
        <form
          className="chat-rename"
          onKeyDown={handleKeyDown}
          onSubmit={(event) => {
            event.preventDefault()
            saveName()
          }}
        >
          <input
            ref={inputRef}
            aria-label="Chat name"
            maxLength={MAX_TITLE_LENGTH}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <button type="submit" className="chat-action" aria-label="Save name" title="Save name">
            <Icon name="check" />
          </button>
        </form>
      </li>
    )
  }

  if (mode === 'delete') {
    return (
      <li className="chat-confirm" onKeyDown={handleKeyDown}>
        <p>
          {busy
            ? "This chat is being answered. You can delete it when that's done."
            : `Delete “${title}”? This can't be undone.`}
        </p>
        <div>
          <button type="button" className="chat-delete" disabled={busy} onClick={onDelete}>
            Delete
          </button>
          <button type="button" ref={cancelRef} onClick={backToTitle}>
            Cancel
          </button>
        </div>
      </li>
    )
  }

  return (
    <li className="chat-row">
      <button
        type="button"
        ref={titleRef}
        className="chat-title"
        title={title}
        aria-current={selected ? 'true' : undefined}
        onClick={onSelect}
      >
        {title}
      </button>
      <button
        type="button"
        className="chat-action"
        aria-label={`Rename ${title}`}
        title="Rename"
        onClick={() => {
          setName(startingName)
          setMode('rename')
        }}
      >
        <Icon name="pencil" />
      </button>
      <button
        type="button"
        className="chat-action"
        aria-label={`Delete ${title}`}
        title={busy ? "Can't delete while it's being answered" : 'Delete'}
        disabled={busy}
        onClick={() => setMode('delete')}
      >
        <Icon name="trash" />
      </button>
    </li>
  )
}
