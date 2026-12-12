import { afterEach, describe, expect, it, vi } from 'vitest'
import completed from '../../docs/examples/analysis_completed_response.json'
import processing from '../../docs/examples/analysis_processing_response.json'
import accepted from '../../docs/examples/analysis_create_response.json'
import failed from '../../docs/examples/analysis_failed_response.json'
import upload from '../../docs/examples/dataset_upload_response.json'
import issue from '../../docs/examples/issue_details_response.json'
import apiError from '../../docs/examples/api_error_response.json'
import { createHttpApi } from '../src/api/client'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  vi.useRealTimers()
})

const baseUrl = 'http://localhost:8000'

describe('HTTP API', () => {
  it('uses the contracted paths, payloads and cancellation options', async () => {
    const fetch = vi
      .fn<typeof globalThis.fetch>()
      .mockResolvedValueOnce(Response.json(upload))
      .mockResolvedValueOnce(Response.json(upload))
      .mockResolvedValueOnce(Response.json(accepted, { status: 202 }))
      .mockResolvedValueOnce(Response.json(failed))
      .mockResolvedValueOnce(Response.json(issue))
      .mockResolvedValueOnce(Response.json({ status: 'ok' }))
    vi.stubGlobal('fetch', fetch)

    const api = createHttpApi({ baseUrl: baseUrl + '/' })
    const file = new File(['text\nХорошее приложение'], 'reviews.csv')
    expect(await api.uploadReviews(file)).toEqual(upload)
    expect(await api.loadDemoReviews()).toEqual(upload)
    expect(await api.createAnalysis({ dataset_id: upload.dataset_id })).toEqual(
      accepted,
    )
    expect(await api.getAnalysis('analysis/№ 1')).toEqual(failed)
    expect(await api.getIssueDetails('analysis/№ 1', 'issue?#')).toEqual(issue)
    expect(await api.getHealth()).toEqual({ status: 'ok' })

    const [
      [uploadUrl, uploadInit],
      [demoUrl, demoInit],
      [createUrl, createInit],
    ] = fetch.mock.calls
    expect(uploadUrl).toBe(baseUrl + '/api/reviews/upload')
    expect(uploadInit).toMatchObject({ method: 'POST', credentials: 'omit' })
    expect(new Headers(uploadInit?.headers).get('Content-Type')).toBeNull()
    expect(new Headers(uploadInit?.headers).get('Accept')).toBe(
      'application/json',
    )
    expect(uploadInit?.body).toBeInstanceOf(FormData)
    expect(Array.from((uploadInit?.body as FormData).keys())).toEqual(['file'])
    expect((uploadInit?.body as FormData).get('file')).toBe(file)

    expect(demoUrl).toBe(baseUrl + '/api/reviews/demo')
    expect(demoInit).toMatchObject({ method: 'POST' })
    expect(demoInit?.body).toBeUndefined()
    expect(createUrl).toBe(baseUrl + '/api/analysis')
    expect(new Headers(createInit?.headers).get('Content-Type')).toBe(
      'application/json',
    )
    expect(createInit?.body).toBe(
      JSON.stringify({ dataset_id: upload.dataset_id }),
    )

    expect(fetch).toHaveBeenNthCalledWith(
      4,
      baseUrl + '/api/analysis/analysis%2F%E2%84%96%201',
      expect.objectContaining({
        method: 'GET',
        cache: 'no-store',
        signal: expect.any(AbortSignal),
      }),
    )
    expect(fetch).toHaveBeenNthCalledWith(
      5,
      baseUrl + '/api/analysis/analysis%2F%E2%84%96%201/issues/issue%3F%23',
      expect.objectContaining({ method: 'GET' }),
    )
    expect(fetch).toHaveBeenNthCalledWith(
      6,
      baseUrl + '/health',
      expect.objectContaining({ method: 'GET' }),
    )
  })

  it('supports a completed analysis being reused and a same-origin API', async () => {
    const completed = { analysis_id: 'analysis_001', status: 'completed' }
    const fetch = vi.fn().mockResolvedValue(Response.json(completed))
    vi.stubGlobal('fetch', fetch)
    const api = createHttpApi({ baseUrl: '' })
    await expect(
      api.createAnalysis({ dataset_id: upload.dataset_id }),
    ).resolves.toEqual(completed)
    expect(fetch.mock.calls[0][0]).toBe('/api/analysis')
  })

  it('preserves backend error code, message, HTTP status and Retry-After', async () => {
    const busy = {
      error: {
        code: 'ANALYSIS_BUSY',
        message: 'Другой анализ ещё выполняется.',
      },
    }
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(Response.json(apiError, { status: 400 }))
        .mockResolvedValueOnce(
          Response.json(busy, { status: 429, headers: { 'Retry-After': '2' } }),
        ),
    )
    const api = createHttpApi({ baseUrl })
    await expect(
      api.uploadReviews(new File([], 'reviews.csv')),
    ).rejects.toMatchObject({
      ...apiError.error,
      status: 400,
      retryAfterSeconds: null,
    })
    await expect(
      api.createAnalysis({ dataset_id: upload.dataset_id }),
    ).rejects.toMatchObject({
      ...busy.error,
      status: 429,
      retryAfterSeconds: 2,
    })
  })

  it('handles non-JSON responses without showing backend HTML', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(
          new Response('<html>proxy error</html>', { status: 502 }),
        )
        .mockResolvedValueOnce(new Response('<html>unexpected page</html>')),
    )
    const api = createHttpApi({ baseUrl })
    await expect(api.getHealth()).rejects.toMatchObject({
      code: 'HTTP_ERROR',
      status: 502,
    })
    await expect(api.getHealth()).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
      status: 200,
    })
  })

  it('reports an unavailable real backend without falling back to mock', async () => {
    vi.stubEnv('VITE_USE_MOCK_API', 'false')
    vi.stubEnv('VITE_API_BASE_URL', baseUrl)
    const fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'))
    vi.stubGlobal('fetch', fetch)
    vi.resetModules()
    const { api } = await import('../src/api')
    const { useMockApi } = await import('../src/api/config')

    expect(useMockApi).toBe(false)
    await expect(api.loadDemoReviews()).rejects.toMatchObject({
      code: 'NETWORK_ERROR',
      status: null,
    })
    expect(fetch).toHaveBeenCalledOnce()
  })

  it('distinguishes a timeout from a caller cancellation', async () => {
    vi.useFakeTimers()
    const fetch = vi.fn<typeof globalThis.fetch>((_, init) => {
      const signal = init?.signal
      return new Promise((_, reject) => {
        signal?.addEventListener('abort', () => reject(signal.reason), {
          once: true,
        })
      })
    })
    vi.stubGlobal('fetch', fetch)

    const api = createHttpApi({ baseUrl, timeoutMs: 100 })
    const timedOut = expect(
      api.getAnalysis('analysis_001'),
    ).rejects.toMatchObject({
      code: 'REQUEST_TIMEOUT',
    })
    await vi.advanceTimersByTimeAsync(100)
    await timedOut

    const controller = new AbortController()
    const cancelled = expect(
      api.getAnalysis('analysis_001', controller.signal),
    ).rejects.toMatchObject({
      name: 'AbortError',
    })
    controller.abort()
    await cancelled
    await expect(
      api.getAnalysis('analysis_001', controller.signal),
    ).rejects.toMatchObject({
      name: 'AbortError',
    })

    expect(fetch).toHaveBeenCalledTimes(2)
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe('runtime response validation', () => {
  const api = createHttpApi({ baseUrl })
  const pending = {
    analysis_id: 'analysis_001',
    status: 'pending',
    stage: null,
    progress: null,
    summary: null,
    issues: [],
  }

  it.each([pending, processing, completed, failed])(
    'accepts a valid $status report',
    async (body) => {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(body)))
      await expect(api.getAnalysis(body.analysis_id)).resolves.toEqual(body)
    },
  )

  it.each([
    ['missing summary', { ...completed, summary: undefined }],
    ['missing issues', { ...completed, issues: undefined }],
    ['unknown status', { ...completed, status: 'ready' }],
    [
      'invalid nullable rating',
      {
        ...completed,
        summary: { ...completed.summary, average_rating: '3.2' },
      },
    ],
    ['invalid stage', { ...processing, stage: 'unknown' }],
    ['progress for pending', { ...pending, progress: 10 }],
    ['unexpected error', { ...pending, error: failed.error }],
    ['non-terminal failure code', { ...failed, error: apiError.error }],
  ])('rejects analysis with %s', async (_label, body) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(body)))
    await expect(api.getAnalysis('analysis_001')).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
      status: 200,
    })
  })

  it.each([
    { ...issue, reviews: [] },
    { ...issue, reviews: [{ ...issue.reviews[0], evidence: undefined }] },
    {
      ...issue,
      reviews: [{ ...issue.reviews[0], evidence: ['missing fragment'] }],
    },
    { ...issue, reviews: [{ ...issue.reviews[0], date: '2026-02-31' }] },
  ])('rejects malformed details', async (body) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(body)))
    await expect(
      api.getIssueDetails('analysis_001', issue.id),
    ).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
  })

  it('rejects malformed dataset, start, health and error responses', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(Response.json({ ...upload, preview: [] }))
        .mockResolvedValueOnce(
          Response.json(
            { analysis_id: 'analysis_001', status: 'failed' },
            { status: 202 },
          ),
        )
        .mockResolvedValueOnce(Response.json({ status: 'ready' }))
        .mockResolvedValueOnce(
          Response.json(
            { error: { code: 'UNRECOGNIZED', message: 'raw proxy error' } },
            { status: 404 },
          ),
        ),
    )
    await expect(api.loadDemoReviews()).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
    })
    await expect(
      api.createAnalysis({ dataset_id: upload.dataset_id }),
    ).rejects.toMatchObject({ code: 'INVALID_RESPONSE' })
    await expect(api.getHealth()).rejects.toMatchObject({
      code: 'INVALID_RESPONSE',
    })
    await expect(api.getAnalysis('analysis_001')).rejects.toMatchObject({
      code: 'HTTP_ERROR',
      status: 404,
    })
  })
})
