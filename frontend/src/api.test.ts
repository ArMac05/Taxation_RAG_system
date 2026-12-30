import { afterEach, expect, test, vi } from 'vitest'

// api.ts reads the address when it's loaded, so load it again for each test
async function loadApi(address: string) {
  vi.resetModules()
  vi.stubEnv('VITE_API_URL', address)
  return import('./api')
}

afterEach(() => vi.unstubAllEnvs())

test.each(['https://api.example', 'https://api.example/'])(
  'wakes the backend at %s, with one slash',
  async (address) => {
    const fetch = vi.fn(async () => new Response('{}'))
    vi.stubGlobal('fetch', fetch)
    const { wakeServer } = await loadApi(address)
    await wakeServer()
    expect(fetch).toHaveBeenCalledExactlyOnceWith('https://api.example/health')
  },
)

test('a backend that cannot be reached does not break the page', async () => {
  vi.stubGlobal('fetch', async () => {
    throw new TypeError('Failed to fetch')
  })
  const { wakeServer } = await loadApi('https://api.example')
  await expect(wakeServer()).resolves.toBeUndefined()
})
