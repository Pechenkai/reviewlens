import type {
  AnalysisCreateResponse,
  AnalysisResult,
  AnalysisStage,
  AnalysisSummary,
  ApiError,
  DatasetUploadResponse,
  HealthResponse,
  Issue,
  IssueDetails,
  IssuePriority,
  IssueReview,
  Review,
} from './types'

export type ResponseValidator<T> = (value: unknown) => value is T

const priorities = { high: true, medium: true, low: true } satisfies Record<
  IssuePriority,
  true
>
const stages = {
  preprocessing: true,
  extraction: true,
  clustering: true,
  aggregation: true,
} satisfies Record<AnalysisStage, true>
type FailureCode = Extract<
  AnalysisResult,
  { status: 'failed' }
>['error']['code']
const failureCodes = {
  ANALYSIS_FAILED: true,
  ANALYSIS_TIMEOUT: true,
  LLM_UNAVAILABLE: true,
} satisfies Record<FailureCode, true>
const errorCodes = {
  ...failureCodes,
  INVALID_CSV: true,
  EMPTY_DATASET: true,
  INVALID_FILE_TYPE: true,
  FILE_TOO_LARGE: true,
  TOO_MANY_REVIEWS: true,
  VALIDATION_ERROR: true,
  DATASET_NOT_FOUND: true,
  ANALYSIS_NOT_FOUND: true,
  ANALYSIS_NOT_COMPLETED: true,
  ISSUE_NOT_FOUND: true,
  INTERNAL_ERROR: true,
  ANALYSIS_BUSY: true,
} satisfies Record<ApiError['error']['code'], true>

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function nonEmpty(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0
}

function finiteBetween(
  value: unknown,
  min: number,
  max = Infinity,
): value is number {
  return (
    typeof value === 'number' &&
    Number.isFinite(value) &&
    value >= min &&
    value <= max
  )
}

function integerBetween(
  value: unknown,
  min: number,
  max = Infinity,
): value is number {
  return finiteBetween(value, min, max) && Number.isInteger(value)
}

function nullableRating(value: unknown) {
  return value === null || finiteBetween(value, 1, 5)
}

function isoDate(value: unknown) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value))
    return false
  const parsed = new Date(value + 'T00:00:00Z')
  return (
    Number.isFinite(parsed.getTime()) &&
    parsed.toISOString().slice(0, 10) === value
  )
}

function httpUrl(value: unknown) {
  if (typeof value !== 'string' || !/^https?:\/\/[^\s]+$/i.test(value))
    return false
  try {
    return Boolean(new URL(value).hostname)
  } catch {
    return false
  }
}

function member(value: unknown, values: object) {
  return typeof value === 'string' && Object.hasOwn(values, value)
}

function arrayOf<T>(
  value: unknown,
  validate: ResponseValidator<T>,
  min = 0,
  max = Infinity,
): value is T[] {
  return (
    Array.isArray(value) &&
    value.length >= min &&
    value.length <= max &&
    value.every(validate)
  )
}

function review(value: unknown): value is Review {
  return (
    object(value) &&
    nonEmpty(value.id) &&
    nonEmpty(value.text) &&
    (value.rating === null || integerBetween(value.rating, 1, 5)) &&
    (value.date === null || isoDate(value.date)) &&
    (value.url === null || httpUrl(value.url))
  )
}

function issue(value: unknown): value is Issue {
  return (
    object(value) &&
    nonEmpty(value.id) &&
    nonEmpty(value.title) &&
    nonEmpty(value.description) &&
    integerBetween(value.review_count, 1, 1000) &&
    finiteBetween(value.review_share, 0, 1) &&
    value.review_share > 0 &&
    nullableRating(value.average_rating) &&
    member(value.priority, priorities)
  )
}

function issueReview(value: unknown): value is IssueReview {
  return (
    review(value) &&
    'evidence' in value &&
    arrayOf(value.evidence, nonEmpty, 1) &&
    value.evidence.every((fragment) => value.text.includes(fragment))
  )
}

function summary(value: unknown): value is AnalysisSummary {
  return (
    object(value) &&
    integerBetween(value.total_reviews, 1, 1000) &&
    (value.negative_reviews === null ||
      integerBetween(value.negative_reviews, 0, 1000)) &&
    integerBetween(value.reviews_with_issues, 0, 1000) &&
    nullableRating(value.average_rating) &&
    integerBetween(value.total_issues, 0) &&
    finiteBetween(value.duration_seconds, 0)
  )
}

function errorDetails(value: unknown, codes: object) {
  return object(value) && nonEmpty(value.message) && member(value.code, codes)
}

export function isApiError(value: unknown): value is ApiError {
  return object(value) && errorDetails(value.error, errorCodes)
}

export function isDataset(value: unknown): value is DatasetUploadResponse {
  return (
    object(value) &&
    nonEmpty(value.dataset_id) &&
    nonEmpty(value.filename) &&
    integerBetween(value.total_reviews, 1, 1000) &&
    nullableRating(value.average_rating) &&
    arrayOf(value.preview, review, 1, 10)
  )
}

export function isAnalysisCreated(
  value: unknown,
  status: number,
): value is AnalysisCreateResponse {
  if (!object(value) || !nonEmpty(value.analysis_id)) return false
  return status === 200
    ? value.status === 'completed'
    : status === 202 &&
        (value.status === 'pending' || value.status === 'processing')
}

export function isAnalysisResult(value: unknown): value is AnalysisResult {
  if (
    !object(value) ||
    !nonEmpty(value.analysis_id) ||
    !Array.isArray(value.issues)
  )
    return false
  if (value.status === 'completed') {
    return (
      value.stage === null &&
      value.progress === 100 &&
      summary(value.summary) &&
      value.issues.every(issue) &&
      !Object.hasOwn(value, 'error')
    )
  }
  if (value.summary !== null || value.issues.length !== 0) return false
  switch (value.status) {
    case 'pending':
      return (
        value.stage === null &&
        value.progress === null &&
        !Object.hasOwn(value, 'error')
      )
    case 'processing':
      return (
        member(value.stage, stages) &&
        (value.progress === null || integerBetween(value.progress, 0, 99)) &&
        !Object.hasOwn(value, 'error')
      )
    case 'failed':
      return (
        value.stage === null &&
        value.progress === null &&
        errorDetails(value.error, failureCodes)
      )
    default:
      return false
  }
}

export function isIssueDetails(value: unknown): value is IssueDetails {
  return (
    issue(value) &&
    'reviews' in value &&
    arrayOf(value.reviews, issueReview, 1, 1000)
  )
}

export function isHealth(value: unknown): value is HealthResponse {
  return object(value) && value.status === 'ok'
}
