// Runs before every test file. The tests use a pretend browser (jsdom), which is fast
// but leaves out a few things the app needs, so they're filled in here.
import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

// A wide screen, so the sidebar starts open
vi.stubGlobal('matchMedia', () => ({
  matches: true,
  addEventListener: () => {},
  removeEventListener: () => {},
}))
vi.stubGlobal('ResizeObserver', class {
  observe() {}
  disconnect() {}
})
Object.defineProperty(HTMLElement.prototype, 'innerText', {
  get(this: HTMLElement) {
    return this.textContent
  },
})

// Every test starts with an empty page and no saved chats
afterEach(() => {
  cleanup()
  localStorage.clear()
})
