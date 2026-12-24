import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, test, vi } from 'vitest'
import App from './App'
import type { Conversation } from './history'
import { fakeServer } from './test/fakeServer'

let server: ReturnType<typeof fakeServer>
beforeEach(() => {
  server = fakeServer()
})

// --- Helpers: what a person does, and what's saved ---------------------------

function chat(id: number, question: string, answer = 'A saved answer', turns = 1): Conversation {
  const turn = {
    question,
    result: { answer, sources: [{ id: 'p501-0001', text: 'A passage', pub_name: 'Pub. 501' }] },
  }
  return { id, updated: id, turns: Array.from({ length: turns }, () => turn) }
}

function openApp(...chats: Conversation[]) {
  if (chats.length > 0) localStorage.setItem('conversations', JSON.stringify(chats))
  render(<App />)
  return userEvent.setup()
}

type User = ReturnType<typeof openApp>

const saved = (): Conversation[] => JSON.parse(localStorage.getItem('conversations') ?? '[]')
const sidebar = () => within(screen.getByRole('navigation', { name: 'Chat history' }))
const button = (name: string) => screen.getByRole('button', { name })
const questionBox = () => screen.getByRole('textbox', { name: 'Your question' })
const ask = (user: User, question: string) => user.type(questionBox(), `${question}{Enter}`)

// --- Asking -------------------------------------------------------------------

describe('asking a question', () => {
  test('shows each stage, then the finished answer, and saves it', async () => {
    const user = openApp()
    await ask(user, 'What is Form 8606?')
    expect(screen.getByText('Searching IRS publications…')).toBeInTheDocument()

    server.sources([{ id: 'p590-a-0001', text: 'A passage', pub_name: 'Pub. 590-A' }])
    expect(await screen.findByText('Writing the answer…')).toBeInTheDocument()

    server.text('It reports')
    expect(await screen.findByText('It reports')).toBeInTheDocument()
    expect(saved()).toEqual([]) // nothing is saved until the answer is complete

    server.done('It reports IRA contributions.')
    expect(await screen.findByText('It reports IRA contributions.')).toBeInTheDocument()
    expect(saved()[0].turns[0].result.answer).toBe('It reports IRA contributions.')
  })

  test('a follow-up sends the whole chat, with the earlier source ids', async () => {
    const user = openApp(chat(1, 'What is Form 8606?', 'It reports contributions.'))
    await user.click(button('What is Form 8606?'))
    await ask(user, 'When is it due?')
    expect(server.requests[0]).toEqual([
      { role: 'user', content: 'What is Form 8606?', source_ids: ['p501-0001'] },
      { role: 'assistant', content: 'It reports contributions.' },
      { role: 'user', content: 'When is it due?' },
    ])
  })

  test.each([
    ['the server reports an error', () => server.error()],
    ['the connection drops', () => server.dropConnection()],
  ])('gives the question back when %s partway', async (_, fail) => {
    const user = openApp()
    await ask(user, 'What is Form 8606?')
    server.text('It rep')
    await screen.findByText('It rep')
    fail()
    expect(await screen.findByRole('alert')).toHaveTextContent('The answer was interrupted')
    expect(questionBox()).toHaveValue('What is Form 8606?')
    expect(saved()).toEqual([])
  })

  test('explains when too many messages were sent', async () => {
    server.failWith(429)
    const user = openApp()
    await ask(user, 'What is Form 8606?')
    expect(await screen.findByRole('alert')).toHaveTextContent("You've sent a lot of messages")
  })

  test('a full chat offers a new one instead of the question box', async () => {
    const user = openApp(chat(1, 'A long chat', 'An answer', 10))
    await user.click(button('A long chat'))
    expect(screen.queryByRole('textbox', { name: 'Your question' })).not.toBeInTheDocument()
    await user.click(button('Start a new chat'))
    expect(questionBox()).toBeInTheDocument()
  })
})

// --- Scrolling ----------------------------------------------------------------

test('opening a chat goes to its end, also when it is as long as the one before', async () => {
  const user = openApp(chat(1, 'First chat'), chat(2, 'Second chat'))
  const content = document.querySelector('.content')!
  Object.defineProperty(content, 'scrollHeight', { value: 1000 })
  await user.click(button('First chat'))
  expect(content.scrollTop).toBe(1000)
  content.scrollTop = 100
  fireEvent.scroll(content) // reading further up
  await user.click(button('Second chat'))
  expect(content.scrollTop).toBe(1000)
})

// --- Renaming -----------------------------------------------------------------

describe('renaming a chat', () => {
  async function rename(user: User, keys: string) {
    await user.click(button('Rename A question'))
    await user.clear(screen.getByRole('textbox', { name: 'Chat name' }))
    await user.keyboard(keys)
  }

  test('Enter saves the new name', async () => {
    const user = openApp(chat(1, 'A question'))
    await rename(user, 'My taxes{Enter}')
    expect(button('My taxes')).toBeInTheDocument()
    expect(saved()[0].title).toBe('My taxes')
  })

  test('Escape keeps the old name', async () => {
    const user = openApp(chat(1, 'A question'))
    await rename(user, 'Oops{Escape}')
    expect(button('A question')).toBeInTheDocument()
    expect(saved()[0].title).toBeUndefined()
  })

  test('an empty name goes back to the question', async () => {
    const user = openApp({ ...chat(1, 'The question'), title: 'A question' })
    await rename(user, '{Enter}')
    expect(button('The question')).toBeInTheDocument()
  })

  test('a long question is not shortened when nothing was changed', async () => {
    const long = 'Q'.repeat(120)
    const user = openApp(chat(1, long))
    await user.click(button(`Rename ${long}`))
    await user.keyboard('{Enter}')
    expect(saved()[0].title).toBeUndefined()
  })
})

// --- Deleting -----------------------------------------------------------------

describe('deleting a chat', () => {
  test('removes it after confirming, and leaves the others', async () => {
    const user = openApp(chat(1, 'Keep me'), chat(2, 'Remove me'))
    await user.click(button('Delete Remove me'))
    expect(saved()).toHaveLength(2) // not yet: it asks first
    await user.click(button('Delete'))
    expect(sidebar().queryByText('Remove me')).not.toBeInTheDocument()
    expect(saved().map((c) => c.id)).toEqual([1])
  })

  test('pressing Enter on the confirmation cancels', async () => {
    const user = openApp(chat(1, 'A question'))
    await user.click(button('Delete A question'))
    await user.keyboard('{Enter}')
    expect(saved()).toHaveLength(1)
    expect(button('A question')).toBeInTheDocument()
  })

  test('also removes it from the old backup', async () => {
    localStorage.setItem('question-history', JSON.stringify([{ id: 1 }, { id: 2 }]))
    const user = openApp(chat(1, 'A question'))
    await user.click(button('Delete A question'))
    await user.click(button('Delete'))
    expect(JSON.parse(localStorage.getItem('question-history')!)).toEqual([{ id: 2 }])
  })

  test('is not possible while the chat is being answered', async () => {
    const user = openApp(chat(1, 'A question'))
    await user.click(button('A question'))
    await user.click(button('Delete A question')) // opened before asking
    await ask(user, 'A follow-up')
    expect(button('Delete')).toBeDisabled()
    server.done('An answer')
    await screen.findByText('An answer')
    expect(button('Delete')).toBeEnabled()
  })
})

// --- Reading and copying answers ------------------------------------------------

describe('an answer', () => {
  const ANSWER = [
    'It costs ~$500 to ~$900.',
    '',
    '1. First',
    '2. Second',
    '',
    '| Period | Due |',
    '|---|---|',
    '| Spring | April 15 |',
  ].join('\n')

  test('shows tables as tables, and leaves ~ alone', async () => {
    const user = openApp(chat(1, 'A question', ANSWER))
    await user.click(button('A question'))
    expect(screen.getByRole('cell', { name: 'April 15' })).toBeInTheDocument()
    expect(screen.getByText('It costs ~$500 to ~$900.')).toBeInTheDocument()
  })

  test('copies with formatting, and as text with the list numbers', async () => {
    const user = openApp(chat(1, 'A question', ANSWER))
    const copied: Record<string, Blob>[] = []
    vi.stubGlobal('ClipboardItem', class { constructor(data: Record<string, Blob>) { copied.push(data) } })
    vi.spyOn(navigator.clipboard, 'write').mockResolvedValue()
    await user.click(button('A question'))
    await user.click(button('Copy'))
    expect(await screen.findByText('Copied')).toBeInTheDocument()
    expect(await copied[0]['text/plain'].text()).toContain('1. First\n2. Second')
    expect(await copied[0]['text/html'].text()).toContain('<table>')
  })

  test('says so when the browser refuses to copy', async () => {
    const user = openApp(chat(1, 'A question'))
    vi.spyOn(navigator.clipboard, 'write').mockRejectedValue(new Error('denied'))
    await user.click(button('A question'))
    await user.click(button('Copy'))
    expect(await screen.findByText("Couldn't copy")).toBeInTheDocument()
  })
})
