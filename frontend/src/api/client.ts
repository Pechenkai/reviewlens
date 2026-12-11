import { ApiRequestError } from './errors'
import type { ReviewLensApi } from './types'

interface HttpClientOptions {
  baseUrl: string
  timeoutMs?: number
}

function createHttpError(response: Response, body: unknown) {
  const retryAfter = response.headers.get('Retry-After')
  const retryAfterSeconds =
    retryAfter && /^\d+$/.test(retryAfter) ? Number(retryAfter) : null

  if (typeof body === 'object' && body !== null && 'error' in body) {
    const { error } = body
    if (
      typeof error === 'object' &&
      error !== null &&
      'code' in error &&
      typeof error.code === 'string' &&
      error.code.trim() &&
      'message' in error &&
      typeof error.message === 'string' &&
      error.message.trim()
    ) {
      return new ApiRequestError(
        error.code,
        error.message,
        response.status,
        retryAfterSeconds,
      )
    }
  }

  return new ApiRequestError(
    'HTTP_ERROR',
    'Сервис вернул ошибку. Попробуйте ещё раз.',
    response.status,
    retryAfterSeconds,
  )
}

export function createHttpApi({
  baseUrl,
  timeoutMs = 10_000,
}: HttpClientOptions): ReviewLensApi {
  const base = baseUrl.trim().replace(/\/+$/, '')

  async function request<T>(
    path: string,
    init: RequestInit,
    signal?: AbortSignal,
  ): Promise<T> {
    signal?.throwIfAborted()

    const controller = new AbortController()
    const forwardAbort = () => controller.abort(signal?.reason)
    signal?.addEventListener('abort', forwardAbort, { once: true })
    const timeout = setTimeout(() => controller.abort(), timeoutMs)

    try {
      const headers = new Headers(init.headers)
      headers.set('Accept', 'application/json')

      const response = await fetch(`${base}${path}`, {
        ...init,
        headers,
        credentials: 'omit',
        signal: controller.signal,
      })
      const body: unknown = await response.json().catch((error: unknown) => {
        if (error instanceof SyntaxError) return undefined
        throw error
      })

      if (!response.ok) throw createHttpError(response, body)
      if (
        body === undefined ||
        body === null ||
        typeof body !== 'object' ||
        Array.isArray(body)
      ) {
        throw new ApiRequestError(
          'INVALID_RESPONSE',
          'Сервис вернул ответ в неожиданном формате.',
          response.status,
        )
      }

      return body as T
    } catch (error) {
      signal?.throwIfAborted()

      if (controller.signal.aborted) {
        throw new ApiRequestError(
          'REQUEST_TIMEOUT',
          'Сервис не ответил вовремя. Попробуйте ещё раз.',
        )
      }
      if (error instanceof ApiRequestError) throw error

      throw new ApiRequestError(
        'NETWORK_ERROR',
        'Не удалось связаться с сервером ReviewLens. Проверьте подключение и повторите запрос.',
      )
    } finally {
      clearTimeout(timeout)
      signal?.removeEventListener('abort', forwardAbort)
    }
  }

  return {
    uploadReviews(file, signal) {
      const body = new FormData()
      body.append('file', file)
      return request('/api/reviews/upload', { method: 'POST', body }, signal)
    },
    loadDemoReviews(signal) {
      return request('/api/reviews/demo', { method: 'POST' }, signal)
    },
    createAnalysis({ dataset_id }, signal) {
      return request(
        '/api/analysis',
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ dataset_id }),
        },
        signal,
      )
    },
    getAnalysis(analysisId, signal) {
      return request(
        `/api/analysis/${encodeURIComponent(analysisId)}`,
        { method: 'GET', cache: 'no-store' },
        signal,
      )
    },
    getIssueDetails(analysisId, issueId, signal) {
      return request(
        `/api/analysis/${encodeURIComponent(analysisId)}/issues/${encodeURIComponent(issueId)}`,
        { method: 'GET' },
        signal,
      )
    },
    getHealth(signal) {
      return request('/health', { method: 'GET' }, signal)
    },
  }
}
