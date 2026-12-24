import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef, useState } from 'react'
import { expect, test, vi } from 'vitest'
import { Composer } from './Composer'

// The pretend browser doesn't lay text out, so give each line of text 24px
function openComposer() {
  const inputRef = createRef<HTMLTextAreaElement>()
  function Page() {
    const [value, setValue] = useState('')
    return (
      <Composer
        value={value}
        minLength={3}
        maxLength={500}
        busy={false}
        placeholder="Ask"
        inputRef={inputRef}
        onChange={setValue}
        onSubmit={vi.fn()}
      />
    )
  }
  Object.defineProperty(HTMLTextAreaElement.prototype, 'scrollHeight', {
    configurable: true,
    get(this: HTMLTextAreaElement) {
      return this.value.split('\n').length * 24
    },
  })
  render(<Page />)
  const box = screen.getByRole('textbox')
  box.style.cssText = 'line-height: 24px; padding: 0px'
  return { user: userEvent.setup(), box, form: box.closest('form')! }
}

test('one line keeps the send button beside the text', async () => {
  const { user, box, form } = openComposer()
  expect(form).not.toHaveAttribute('data-tall')
  await user.type(box, 'One line')
  expect(form).not.toHaveAttribute('data-tall')
})

test('a second line moves the text above the button, and removing it moves it back', async () => {
  const { user, box, form } = openComposer()
  await user.type(box, 'One{Shift>}{Enter}{/Shift}T')
  expect(form).toHaveAttribute('data-tall')
  await user.type(box, '{Backspace}{Backspace}')
  expect(form).not.toHaveAttribute('data-tall')
})
