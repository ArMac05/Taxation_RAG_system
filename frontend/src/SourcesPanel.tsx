import type { Source } from './api'
import { nameSections } from './sections'

export function SourcesPanel({ sources }: { sources: Source[] }) {
  return (
    <aside className="sources" aria-label="Passages searched">
      <h2>Passages searched</h2>
      {sources.map((source, index) => (
        <details key={index}>
          <summary>{nameSections(source.section)}</summary>
          <p>{source.text}</p>
        </details>
      ))}
    </aside>
  )
}
