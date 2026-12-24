import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, test, vi } from 'vitest'
import { useStickToBottom } from './useStickToBottom'

// The pretend browser doesn't lay pages out, so these tests set the sizes themselves:
// 1000px of content in a 400px box, which makes 600 the end
let contentHeight: number
let boxHeight: number
let sizeChanged: () => void

beforeEach(() => {
  contentHeight = 1000
  boxHeight = 400
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: () => void) {
      sizeChanged = callback
    }
    observe() {}
    disconnect() {}
  })
})

function Page({ chat, active = true }: { chat: number; active?: boolean }) {
  const { boxRef, stick } = useStickToBottom(chat, active)
  return (
    <>
      <div
        data-testid="box"
        ref={(box) => {
          boxRef.current = box
          if (!box) return
          let top = 0
          Object.defineProperties(box, {
            scrollHeight: { configurable: true, get: () => contentHeight },
            clientHeight: { configurable: true, get: () => boxHeight },
            scrollTop: {
              configurable: true,
              get: () => top,
              set: (value: number) => {
                top = Math.min(value, contentHeight - boxHeight)
              },
            },
          })
        }}
      >
        <div />
      </div>
      <button onClick={stick}>stick</button>
    </>
  )
}

const box = () => screen.getByTestId('box')

function scrollTo(top: number) {
  box().scrollTop = top
  fireEvent.scroll(box())
}

test('starts at the end', () => {
  render(<Page chat={1} />)
  expect(box().scrollTop).toBe(600)
})

test('stays at the end when an answer grows or the message box takes space', () => {
  render(<Page chat={1} />)
  contentHeight = 1200
  sizeChanged()
  expect(box().scrollTop).toBe(800)
  boxHeight = 300
  sizeChanged()
  expect(box().scrollTop).toBe(900)
})

test('scrolling up lets go, and scrolling back to the end holds on again', () => {
  render(<Page chat={1} />)
  scrollTo(570)
  contentHeight = 1200
  sizeChanged()
  expect(box().scrollTop).toBe(570)
  scrollTo(800)
  contentHeight = 1300
  sizeChanged()
  expect(box().scrollTop).toBe(900)
})

test('the start screen shows its top', () => {
  render(<Page chat={1} active={false} />)
  expect(box().scrollTop).toBe(0)
})
