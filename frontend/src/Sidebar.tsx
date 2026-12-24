import { useRef } from 'react'
import { ChatRow } from './ChatRow'
import type { Conversation } from './history'
import { Icon } from './Icon'

interface SidebarProps {
  conversations: Conversation[]
  selectedId: number | null
  busyId: number | null // the chat being answered
  onSelect: (id: number | null) => void
  onRename: (id: number, title: string) => void
  onDelete: (id: number) => void
}

export function Sidebar({
  conversations,
  selectedId,
  busyId,
  onSelect,
  onRename,
  onDelete,
}: SidebarProps) {
  const newChatRef = useRef<HTMLButtonElement>(null)

  return (
    <nav className="sidebar" aria-label="Chat history">
      <button
        type="button"
        ref={newChatRef}
        className="new-question"
        onClick={() => onSelect(null)}
      >
        <Icon name="plus" />
        New chat
      </button>

      <h2>Recent</h2>
      {conversations.length === 0 && <p>Your chats will appear here.</p>}
      <ul>
        {conversations.map((conversation) => (
          <ChatRow
            key={conversation.id}
            conversation={conversation}
            selected={conversation.id === selectedId}
            busy={conversation.id === busyId}
            onSelect={() => onSelect(conversation.id)}
            onRename={(title) => onRename(conversation.id, title)}
            onDelete={() => {
              onDelete(conversation.id)
              newChatRef.current?.focus() // the button they pressed is gone
            }}
          />
        ))}
      </ul>
    </nav>
  )
}
