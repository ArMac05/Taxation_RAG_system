import { type MouseEvent, useEffect, useState } from 'react'
import { Icon } from './Icon'

const LABELS = { ready: 'Copy', copied: 'Copied', failed: "Couldn't copy" }

// The answer as plain text. The browser leaves out list numbers and bullets when it
// turns a page into text, so they're written into a hidden copy first.
function plainText(answer: HTMLElement): string {
  const copy = answer.cloneNode(true) as HTMLElement
  for (const item of copy.querySelectorAll('li')) {
    const list = item.parentElement
    const number = list instanceof HTMLOListElement && list.start + [...list.children].indexOf(item)
    item.prepend(number === false ? '- ' : `${number}. `)
  }
  copy.style.cssText = 'position: fixed; left: -9999px'
  document.body.append(copy) // line breaks are only worked out for text on the page
  const text = copy.innerText
  copy.remove()
  return text
}

// Copies the answer next to it as it looks on the page: with formatting for
// documents and email, and as plain text (no ** or #) everywhere else.
async function copyAnswer(answer: HTMLElement): Promise<void> {
  const html = new Blob([answer.innerHTML], { type: 'text/html' })
  const text = new Blob([plainText(answer)], { type: 'text/plain' })
  await navigator.clipboard.write([new ClipboardItem({ 'text/html': html, 'text/plain': text })])
}

export function CopyButton() {
  const [state, setState] = useState<keyof typeof LABELS>('ready')

  useEffect(() => {
    if (state === 'ready') return
    const timer = setTimeout(() => setState('ready'), 2000)
    return () => clearTimeout(timer)
  }, [state])

  async function handleClick(event: MouseEvent<HTMLButtonElement>) {
    const answer = event.currentTarget.closest('.turn')?.querySelector<HTMLElement>('.answer')
    try {
      if (!answer) throw new Error('No answer to copy')
      await copyAnswer(answer)
      setState('copied')
    } catch {
      setState('failed') // the browser can refuse access to the clipboard
    }
  }

  return (
    <button type="button" className="text-button copy-button" onClick={handleClick}>
      <Icon name={state === 'copied' ? 'check' : 'copy'} />
      <span role="status">{LABELS[state]}</span>
    </button>
  )
}
