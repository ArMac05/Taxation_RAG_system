import { conversationTitle, type Conversation } from './history'
import { Icon } from './Icon'

interface SidebarProps {
  conversations: Conversation[]
  selectedId: number | null
  onSelect: (id: number | null) => void
}

export function Sidebar({ conversations, selectedId, onSelect }: SidebarProps) {
  return (
    <nav className="sidebar" aria-label="Chat history">
      <button type="button" className="new-question" onClick={() => onSelect(null)}>
        <Icon name="plus" />
        New chat
      </button>

      <h2>Recent</h2>
      {conversations.length === 0 && <p>Your chats will appear here.</p>}
      <ul>
        {conversations.map((conversation) => {
          const title = conversationTitle(conversation)
          return (
            <li key={conversation.id}>
              <button
                type="button"
                title={title}
                aria-current={conversation.id === selectedId ? 'true' : undefined}
                onClick={() => onSelect(conversation.id)}
              >
                {title}
              </button>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}
