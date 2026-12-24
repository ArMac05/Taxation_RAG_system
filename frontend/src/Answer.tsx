import type { ComponentProps } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

// Tables need remark-gfm. A single ~ stays as it is: answers use it for "about", as in ~$500
const PLUGINS: ComponentProps<typeof Markdown>['remarkPlugins'] = [
  [remarkGfm, { singleTilde: false }],
]

// A wide table scrolls inside its own box, so the page doesn't scroll sideways on phones
const COMPONENTS: ComponentProps<typeof Markdown>['components'] = {
  table: ({ children }) => (
    <div className="table-scroll" tabIndex={0} role="region" aria-label="Table">
      <table>{children}</table>
    </div>
  ),
}

// Claude's answer, with its formatting
export function Answer({ text }: { text: string }) {
  return (
    <div className="answer">
      <Markdown remarkPlugins={PLUGINS} components={COMPONENTS}>
        {text}
      </Markdown>
    </div>
  )
}
