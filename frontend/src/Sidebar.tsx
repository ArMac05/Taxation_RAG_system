import type { HistoryEntry } from './history'
import { Icon } from './Icon'

interface SidebarProps {
  entries: HistoryEntry[]
  selectedId: number | null
  onSelect: (id: number | null) => void
}

export function Sidebar({ entries, selectedId, onSelect }: SidebarProps) {
  return (
    <nav className="sidebar" aria-label="Question history">
      <button type="button" className="new-question" onClick={() => onSelect(null)}>
        <Icon name="plus" />
        New question
      </button>

      <h2>Recent</h2>
      {entries.length === 0 && <p>Your questions will appear here.</p>}
      <ul>
        {entries.map((entry) => (
          <li key={entry.id}>
            <button
              type="button"
              title={entry.question}
              aria-current={entry.id === selectedId ? 'true' : undefined}
              onClick={() => onSelect(entry.id)}
            >
              {entry.question}
            </button>
          </li>
        ))}
      </ul>
    </nav>
  )
}
