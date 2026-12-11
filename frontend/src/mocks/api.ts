import failedExample from '../../../docs/examples/analysis_failed_response.json'
import timeoutExample from '../../../docs/examples/analysis_timeout_response.json'
import uploadError from '../../../docs/examples/api_error_response.json'
import { ApiRequestError } from '../api/errors'
import type {
  AnalysisResult,
  AnalysisStage,
  DatasetUploadResponse,
  ReviewLensApi,
} from '../api/types'
import { readReviewsCsv } from './csv'
import { averageRating, createDemoDataset } from './demo-data'
import type { DatasetContent } from './demo-data'

const scenarios = [
  'success',
  'empty',
  'failed',
  'timeout',
  'invalid-upload',
  'unavailable',
] as const
export type MockScenario = (typeof scenarios)[number]

export function readMockScenario(value: string | undefined): MockScenario {
  return scenarios.find((scenario) => scenario === value) ?? 'success'
}

const requestLatencyMs = 200
const pendingMs = 700
const stageMs = 1_500
const stages: readonly AnalysisStage[] = [
  'preprocessing',
  'extraction',
  'clustering',
  'aggregation',
]

interface MockDataset extends DatasetContent {
  id: string
  latestAnalysis?: MockAnalysis
}

interface MockAnalysis {
  id: string
  dataset: MockDataset
  acceptedAt: number
  failure: Extract<AnalysisResult, { status: 'failed' }>['error'] | null
}

async function waitForResponse(signal?: AbortSignal) {
  signal?.throwIfAborted()
  await new Promise<void>((resolve, reject) => {
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', abort)
      resolve()
    }, requestLatencyMs)
    const abort = () => {
      clearTimeout(timer)
      reject(signal?.reason)
    }
    signal?.addEventListener('abort', abort, { once: true })
  })
  signal?.throwIfAborted()
}

function getSnapshot(analysis: MockAnalysis, now: number): AnalysisResult {
  const active = {
    analysis_id: analysis.id,
    progress: null,
    summary: null,
    issues: [],
  }
  const elapsed = now - analysis.acceptedAt
  if (elapsed < pendingMs) {
    return { ...active, status: 'pending', stage: null }
  }

  const processingMs = elapsed - pendingMs
  const stage = stages[Math.floor(processingMs / stageMs)]
  if (stage !== undefined) {
    return { ...active, status: 'processing', stage }
  }
  if (analysis.failure) {
    return { ...active, status: 'failed', stage: null, error: analysis.failure }
  }

  const { reviews, issues } = analysis.dataset
  const related = new Set<string>()
  const issueSummaries = issues.map(({ reviews: issueReviews, ...issue }) => {
    for (const review of issueReviews) related.add(review.id)
    return issue
  })
  issueSummaries.sort(
    (a, b) => b.review_count - a.review_count || a.id.localeCompare(b.id),
  )

  const rating = averageRating(reviews)
  return {
    analysis_id: analysis.id,
    status: 'completed',
    stage: null,
    progress: 100,
    summary: {
      total_reviews: reviews.length,
      negative_reviews:
        rating === null
          ? null
          : reviews.filter(({ rating }) => rating !== null && rating <= 2)
              .length,
      reviews_with_issues: related.size,
      average_rating: rating,
      total_issues: issues.length,
      duration_seconds: (stages.length * stageMs) / 1000,
    },
    issues: issueSummaries,
  }
}

export function createMockApi(
  scenario: MockScenario = 'success',
): ReviewLensApi {
  const datasets = new Map<string, MockDataset>()
  const analyses = new Map<string, MockAnalysis>()
  let activeAnalysis: MockAnalysis | undefined

  function saveDataset(content: DatasetContent): DatasetUploadResponse {
    const id = `mock_dataset_${datasets.size + 1}`
    datasets.set(id, { ...content, id })
    return {
      dataset_id: id,
      filename: content.filename,
      total_reviews: content.reviews.length,
      average_rating: averageRating(content.reviews),
      preview: structuredClone(content.reviews.slice(0, 10)),
    }
  }

  function findAnalysis(id: string) {
    const analysis = analyses.get(id)
    if (!analysis)
      throw new ApiRequestError('ANALYSIS_NOT_FOUND', 'Анализ не найден.', 404)
    return analysis
  }

  return {
    async uploadReviews(file, signal) {
      await waitForResponse(signal)
      if (scenario === 'invalid-upload') {
        throw new ApiRequestError(
          uploadError.error.code,
          uploadError.error.message,
          400,
        )
      }
      const reviews = await readReviewsCsv(file)
      signal?.throwIfAborted()
      return saveDataset({ filename: file.name, reviews, issues: [] })
    },
    async loadDemoReviews(signal) {
      await waitForResponse(signal)
      return saveDataset(createDemoDataset(scenario === 'empty'))
    },
    async createAnalysis({ dataset_id }, signal) {
      await waitForResponse(signal)
      if (!dataset_id) {
        throw new ApiRequestError(
          'VALIDATION_ERROR',
          'Укажите идентификатор набора.',
          422,
        )
      }

      const dataset = datasets.get(dataset_id)
      if (!dataset)
        throw new ApiRequestError(
          'DATASET_NOT_FOUND',
          'Набор отзывов не найден.',
          404,
        )

      const now = performance.now()
      const previous = dataset.latestAnalysis
      if (previous) {
        const { status } = getSnapshot(previous, now)
        if (status !== 'failed') return { analysis_id: previous.id, status }
      }

      if (activeAnalysis) {
        const { status } = getSnapshot(activeAnalysis, now)
        if (status === 'pending' || status === 'processing') {
          throw new ApiRequestError(
            'ANALYSIS_BUSY',
            'Другой анализ ещё выполняется.',
            429,
            2,
          )
        }
      }
      if (scenario === 'unavailable') {
        throw new ApiRequestError(
          'LLM_UNAVAILABLE',
          failedExample.error.message,
          503,
        )
      }

      let failure: MockAnalysis['failure'] = null
      if (!previous && scenario === 'failed') {
        failure = {
          code: 'LLM_UNAVAILABLE',
          message: failedExample.error.message,
        }
      }
      if (!previous && scenario === 'timeout') {
        failure = {
          code: 'ANALYSIS_TIMEOUT',
          message: timeoutExample.error.message,
        }
      }
      const id = `mock_analysis_${analyses.size + 1}`
      const analysis = { id, dataset, acceptedAt: now, failure }
      dataset.latestAnalysis = analysis
      analyses.set(id, analysis)
      activeAnalysis = analysis
      return { analysis_id: id, status: 'pending' }
    },
    async getAnalysis(analysisId, signal) {
      await waitForResponse(signal)
      return structuredClone(
        getSnapshot(findAnalysis(analysisId), performance.now()),
      )
    },
    async getIssueDetails(analysisId, issueId, signal) {
      await waitForResponse(signal)
      const analysis = findAnalysis(analysisId)
      if (getSnapshot(analysis, performance.now()).status !== 'completed') {
        throw new ApiRequestError(
          'ANALYSIS_NOT_COMPLETED',
          'Анализ ещё не завершён.',
          409,
        )
      }

      const issue = analysis.dataset.issues.find(({ id }) => id === issueId)
      if (!issue)
        throw new ApiRequestError(
          'ISSUE_NOT_FOUND',
          'Проблема не найдена.',
          404,
        )
      return structuredClone(issue)
    },
    async getHealth(signal) {
      await waitForResponse(signal)
      return { status: 'ok' }
    },
  }
}
