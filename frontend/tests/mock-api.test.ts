import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { IssueDetails } from '../src/api/types'
import { createMockApi } from '../src/mocks/api'

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

async function respond<T>(request: Promise<T>): Promise<T> {
  const result = request.then(
    (value) => ({ ok: true, value }) as const,
    (error: unknown) => ({ ok: false, error }) as const,
  )
  await vi.advanceTimersByTimeAsync(200)
  const response = await result
  if (!response.ok) throw response.error
  return response.value
}

describe('mock API', () => {
  it('creates a new dataset on import and keeps a single active analysis slot', async () => {
    const api = createMockApi()
    expect(await respond(api.getHealth())).toEqual({ status: 'ok' })

    const demo = await respond(api.loadDemoReviews())
    const anotherDemo = await respond(api.loadDemoReviews())
    expect(demo.dataset_id).not.toBe(anotherDemo.dataset_id)
    expect(demo.total_reviews).toBe(240)
    expect(demo.preview).toHaveLength(10)

    const starts = await respond(
      Promise.all([
        api.createAnalysis({ dataset_id: demo.dataset_id }),
        api.createAnalysis({ dataset_id: demo.dataset_id }),
      ]),
    )
    const [accepted] = starts
    expect(starts[1]).toEqual(accepted)
    expect(accepted.status).toBe('pending')
    const id = accepted.analysis_id
    expect(await respond(api.getAnalysis(id))).toEqual({
      analysis_id: id,
      status: 'pending',
      stage: null,
      progress: null,
      summary: null,
      issues: [],
    })
    await expect(
      respond(api.createAnalysis({ dataset_id: anotherDemo.dataset_id })),
    ).rejects.toMatchObject({
      code: 'ANALYSIS_BUSY',
      status: 429,
      retryAfterSeconds: 2,
    })
    await expect(
      respond(api.getIssueDetails(id, 'issue_001')),
    ).rejects.toMatchObject({
      code: 'ANALYSIS_NOT_COMPLETED',
      status: 409,
    })

    for (const stage of [
      'preprocessing',
      'extraction',
      'clustering',
      'aggregation',
    ]) {
      expect(await respond(api.getAnalysis(id))).toMatchObject({
        status: 'processing',
        stage,
        progress: null,
        summary: null,
        issues: [],
      })
      await vi.advanceTimersByTimeAsync(1_300)
    }

    const result = await respond(api.getAnalysis(id))
    if (result.status !== 'completed')
      throw new Error('Expected a completed mock analysis')
    expect(result.summary).toMatchObject({
      total_reviews: demo.total_reviews,
      average_rating: demo.average_rating,
      total_issues: 8,
      duration_seconds: 6,
    })
    expect(result.issues).toHaveLength(8)
    expect(result.progress).toBe(100)
    expect(new Set(result.issues.map(({ priority }) => priority))).toEqual(
      new Set(['high', 'medium', 'low']),
    )
    const counts = result.issues.map(({ review_count }) => review_count)
    expect(counts).toEqual([...counts].sort((a, b) => b - a))

    const details: IssueDetails[] = await respond(
      Promise.all(
        result.issues.map((issue) => api.getIssueDetails(id, issue.id)),
      ),
    )
    for (const issue of details) {
      expect(issue.reviews).toHaveLength(issue.review_count)
      expect(issue.review_share).toBe(issue.review_count / demo.total_reviews)
      expect(new Set(issue.reviews.map((review) => review.id)).size).toBe(
        issue.review_count,
      )
      expect(issue.reviews.map(({ id }) => id)).toEqual(
        issue.reviews.map(({ id }) => id).sort(),
      )
      expect(
        issue.reviews.every(
          ({ evidence, text }) =>
            evidence.length > 0 &&
            evidence.every((fragment) => fragment && text.includes(fragment)),
        ),
      ).toBe(true)
    }
    const related = details.flatMap(({ reviews }) =>
      reviews.map(({ id }) => id),
    )
    expect(new Set(related).size).toBeLessThan(related.length)
    expect(result.summary.reviews_with_issues).toBe(new Set(related).size)
    expect(result.summary.reviews_with_issues).not.toBe(
      result.summary.negative_reviews,
    )
    expect(
      await respond(api.createAnalysis({ dataset_id: demo.dataset_id })),
    ).toEqual({
      analysis_id: id,
      status: 'completed',
    })
    expect(
      await respond(api.createAnalysis({ dataset_id: anotherDemo.dataset_id })),
    ).toMatchObject({
      status: 'pending',
    })
  })

  it('returns an empty report and keeps missing ratings nullable', async () => {
    const api = createMockApi('empty')
    const demo = await respond(api.loadDemoReviews())
    const { analysis_id } = await respond(
      api.createAnalysis({ dataset_id: demo.dataset_id }),
    )
    await vi.advanceTimersByTimeAsync(7_000)
    expect(demo.average_rating).toBeNull()
    expect(await respond(api.getAnalysis(analysis_id))).toMatchObject({
      status: 'completed',
      issues: [],
      summary: {
        total_reviews: 2,
        average_rating: null,
        negative_reviews: null,
        reviews_with_issues: 0,
        total_issues: 0,
      },
    })
    await expect(
      respond(api.getIssueDetails(analysis_id, 'missing')),
    ).rejects.toMatchObject({
      code: 'ISSUE_NOT_FOUND',
      status: 404,
    })
  })

  it.each([
    ['failed', 'LLM_UNAVAILABLE'],
    ['timeout', 'ANALYSIS_TIMEOUT'],
  ] as const)(
    'handles the %s scenario and retries with a new ID',
    async (scenario, code) => {
      const api = createMockApi(scenario)
      const { dataset_id } = await respond(api.loadDemoReviews())
      const first = await respond(api.createAnalysis({ dataset_id }))
      await vi.advanceTimersByTimeAsync(7_000)
      const failed = await respond(api.getAnalysis(first.analysis_id))
      expect(failed).toMatchObject({
        status: 'failed',
        error: { code },
        stage: null,
        progress: null,
        summary: null,
        issues: [],
      })
      const retry = await respond(api.createAnalysis({ dataset_id }))
      expect(retry.status).toBe('pending')
      expect(retry.analysis_id).not.toBe(first.analysis_id)
      await vi.advanceTimersByTimeAsync(7_000)
      expect(await respond(api.getAnalysis(retry.analysis_id))).toMatchObject({
        status: 'completed',
      })
      expect(await respond(api.getAnalysis(first.analysis_id))).toEqual(failed)
    },
  )

  it('returns unavailable and missing-resource errors and supports cancellation', async () => {
    const api = createMockApi('unavailable')
    const { dataset_id } = await respond(api.loadDemoReviews())
    await expect(
      respond(api.createAnalysis({ dataset_id })),
    ).rejects.toMatchObject({
      code: 'LLM_UNAVAILABLE',
      status: 503,
    })
    await expect(
      respond(api.createAnalysis({ dataset_id: 'missing' })),
    ).rejects.toMatchObject({
      code: 'DATASET_NOT_FOUND',
      status: 404,
    })
    await expect(respond(api.getAnalysis('missing'))).rejects.toMatchObject({
      code: 'ANALYSIS_NOT_FOUND',
      status: 404,
    })
    const controller = new AbortController()
    const cancelled = expect(
      api.loadDemoReviews(controller.signal),
    ).rejects.toMatchObject({
      name: 'AbortError',
    })
    controller.abort()
    await cancelled
    expect(vi.getTimerCount()).toBe(0)
  })

  it('imports UTF-8 BOM CSV with escaped quotes, line breaks and repeated external IDs', async () => {
    const api = createMockApi()
    const original = ' Отзыв, с "кавычками"\r\nи переносом '
    const csv = [
      '\uFEFFid,url,text,date,rating,extra',
      'same,https://example.com/1," Отзыв, с ""кавычками""\r\nи переносом ",2024-02-29,2,a',
      '',
      'same,,Всё работает,,,b',
      ...Array.from(
        { length: 10 },
        (_, index) => `same,,Другой отзыв ${index},,5,c`,
      ),
    ].join('\r\n')
    const file = new File([csv], 'REVIEWS.CSV', {
      type: 'application/octet-stream',
    })
    const dataset = await respond(api.uploadReviews(file))
    expect(dataset).toMatchObject({
      filename: 'REVIEWS.CSV',
      total_reviews: 12,
      average_rating: 52 / 11,
    })
    expect(dataset.preview).toHaveLength(10)
    expect(dataset.preview.slice(0, 2)).toMatchObject([
      {
        text: original,
        rating: 2,
        date: '2024-02-29',
        url: 'https://example.com/1',
      },
      { text: 'Всё работает', rating: null, date: null, url: null },
    ])
    expect(new Set(dataset.preview.map(({ id }) => id)).size).toBe(10)

    const { analysis_id } = await respond(
      api.createAnalysis({ dataset_id: dataset.dataset_id }),
    )
    await vi.advanceTimersByTimeAsync(7_000)
    expect(await respond(api.getAnalysis(analysis_id))).toMatchObject({
      status: 'completed',
      issues: [],
      summary: { total_reviews: 12, negative_reviews: 1, total_issues: 0 },
    })
  })

  it.each([
    ['reviews.txt', ['text\nХорошо'], 'INVALID_FILE_TYPE', 422],
    ['reviews.csv', ['rating\n5'], 'INVALID_CSV', 400],
    ['reviews.csv', ['text,text\nХорошо,Хорошо'], 'INVALID_CSV', 400],
    ['reviews.csv', ['text\n"Незакрытые кавычки'], 'INVALID_CSV', 400],
    ['reviews.csv', [new Uint8Array([0xff])], 'INVALID_CSV', 400],
    ['reviews.csv', ['text\n'], 'EMPTY_DATASET', 422],
    ['reviews.csv', ['text,rating\nХорошо,6'], 'INVALID_CSV', 422],
    ['reviews.csv', ['text,date\nХорошо,2025-02-29'], 'INVALID_CSV', 422],
    ['reviews.csv', ['text,url\nХорошо,ftp://example.com'], 'INVALID_CSV', 422],
    ['reviews.csv', ['text,rating\nХорошо'], 'INVALID_CSV', 422],
    ['reviews.csv', ['text\n"   "'], 'INVALID_CSV', 422],
    ['reviews.csv', ['text\n' + 'OK\n'.repeat(1001)], 'TOO_MANY_REVIEWS', 413],
    ['reviews.csv', ['text\n' + 'a'.repeat(5_000_000)], 'FILE_TOO_LARGE', 413],
  ] satisfies Array<[string, BlobPart[], string, number]>)(
    'rejects invalid CSV import for %s (%#)',
    async (filename, input, code, status) => {
      const api = createMockApi()
      await expect(
        respond(api.uploadReviews(new File(input, filename))),
      ).rejects.toMatchObject({
        code,
        status,
      })
    },
  )

  it('can force a contract-shaped upload error for a valid CSV', async () => {
    const api = createMockApi('invalid-upload')
    const file = new File(['text\nХорошо'], 'reviews.csv')
    await expect(respond(api.uploadReviews(file))).rejects.toMatchObject({
      code: 'INVALID_CSV',
      status: 400,
      message: 'CSV-файл не содержит обязательную колонку text.',
    })
  })
})
