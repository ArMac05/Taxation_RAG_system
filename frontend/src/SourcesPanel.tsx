import type { Source } from './api'
import { nameSections } from './sections'

// e.g. "Pub. 501 (2025)"; old saved answers fall back to their Pub 17 section name
function sourceTitle(source: Source): string {
  if (!source.pub_name) return nameSections(source.section ?? 'Publication 17')
  return source.edition ? `${source.pub_name} (${source.edition})` : source.pub_name
}

// The most specific place in the publication: the section, then the heading under it
function sourcePlace(source: Source): string | null {
  const section = source.section_path?.at(-1)
  const heading = source.heading
  if (section && heading && heading !== section) return `${section} · ${heading}`
  return section ?? heading ?? null
}

interface SourcesPanelProps {
  sources: Source[]
  label?: string // which answer these belong to, e.g. "Answer 2 of 3"
}

export function SourcesPanel({ sources, label }: SourcesPanelProps) {
  return (
    <aside className="sources" aria-label="Passages searched">
      <h2>Passages searched</h2>
      {label && <p className="sources-label">{label}</p>}
      {sources.map((source, index) => {
        const place = sourcePlace(source)
        return (
          <details key={index}>
            <summary>
              <span className="source-title">{sourceTitle(source)}</span>
              {place && <span className="source-place">{place}</span>}
            </summary>
            {source.section_path && source.section_path.length > 1 && (
              <p className="source-path">{source.section_path.join(' › ')}</p>
            )}
            <p>{source.text}</p>
            <p className="source-links">
              {source.url && (
                <a href={source.url} target="_blank" rel="noreferrer">
                  Read on IRS.gov
                </a>
              )}
              {source.also_in && source.also_in.length > 0 && (
                <span>Also in {source.also_in.join(', ')}</span>
              )}
            </p>
          </details>
        )
      })}
    </aside>
  )
}
