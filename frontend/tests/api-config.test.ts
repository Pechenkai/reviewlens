import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

it('selects the mock API and applies the configured scenario without a network request', async () => {
  vi.stubEnv('VITE_USE_MOCK_API', 'true')
  vi.stubEnv('VITE_MOCK_SCENARIO', 'empty')
  const fetch = vi.fn()
  vi.stubGlobal('fetch', fetch)
  vi.resetModules()
  vi.useFakeTimers()
  const { api } = await import('../src/api')
  const { useMockApi } = await import('../src/api/config')

  const response = api.loadDemoReviews()
  await vi.runAllTimersAsync()
  await expect(response).resolves.toMatchObject({
    total_reviews: 2,
    average_rating: null,
  })
  expect(useMockApi).toBe(true)
  expect(fetch).not.toHaveBeenCalled()
})

it.each([
  ['true', true],
  ['false', false],
] as const)(
  'shows the synthetic-data label only in mock mode (%s)',
  async (mode, expected) => {
    vi.stubEnv('VITE_USE_MOCK_API', mode)
    vi.resetModules()
    const { default: App } = await import('../src/App')
    const html = renderToStaticMarkup(createElement(App))

    expect(html).toContain('Анализ отзывов')
    expect(html.includes('данные имитированы')).toBe(expected)
  },
)
