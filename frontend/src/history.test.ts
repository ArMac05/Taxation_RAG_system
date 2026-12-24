import { describe, expect, test } from 'vitest'
import { addTurn, type Conversation, loadConversations, type Turn } from './history'

const turn = (question: string): Turn => ({ question, result: { answer: 'An answer', sources: [] } })
const chat = (id: number, question: string): Conversation => ({ id, updated: id, turns: [turn(question)] })

describe('loading saved chats', () => {
  test('questions saved before chats existed become chats', () => {
    localStorage.setItem('question-history', JSON.stringify([{ id: 7, ...turn('An old question') }]))
    const [loaded] = loadConversations()
    expect(loaded.id).toBe(7)
    expect(loaded.turns[0].question).toBe('An old question')
  })

  test('damaged storage gives no chats instead of crashing', () => {
    localStorage.setItem('conversations', '{not json')
    expect(loadConversations()).toEqual([])
  })

  test('one damaged chat is skipped and the others are kept', () => {
    localStorage.setItem('conversations', JSON.stringify([{ id: 'wrong' }, chat(2, 'A good one')]))
    expect(loadConversations().map((c) => c.id)).toEqual([2])
  })
})

test('a new answer moves its chat to the top', () => {
  const updated = addTurn([chat(1, 'First'), chat(2, 'Second')], 2, turn('A follow-up'))
  expect(updated.map((c) => c.id)).toEqual([2, 1])
  expect(updated[0].turns).toHaveLength(2)
})

test('only the 50 newest chats are kept', () => {
  const fifty = Array.from({ length: 50 }, (_, i) => chat(i, `Question ${i}`))
  const updated = addTurn(fifty, 999, turn('One more'))
  expect(updated).toHaveLength(50)
  expect(updated[0].id).toBe(999)
})
