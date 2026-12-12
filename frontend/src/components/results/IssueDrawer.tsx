import { useQuery } from '@tanstack/react-query'
import { ArrowUpRight, LoaderCircle, RotateCw, Star, X } from 'lucide-react'
import { useId, useLayoutEffect, useRef } from 'react'
import { api } from '../../api'
import { ApiRequestError } from '../../api/errors'
import type { Issue, IssueReview } from '../../api/types'
import {
  formatDate,
  formatInteger,
  formatRating,
  formatShare,
} from '../../lib/format'
import { Button, ErrorNotice } from '../ui'
import { PriorityBadge } from './PriorityBadge'

function EvidenceText({
  text,
  evidence,
}: Pick<IssueReview, 'text' | 'evidence'>) {
  const matches = evidence
    .map((fragment) => {
      const start = text.indexOf(fragment)
      return { start, end: start + fragment.length }
    })
    .filter(({ start, end }) => start >= 0 && end > start)
    .sort((a, b) => a.start - b.start)

  const ranges: typeof matches = []
  for (const match of matches) {
    const previous = ranges.at(-1)
    if (previous && match.start <= previous.end) {
      previous.end = Math.max(previous.end, match.end)
    } else {
      ranges.push(match)
    }
  }

  let cursor = 0
  const sections = ranges.map(({ start, end }) => {
    const before = text.slice(cursor, start)
    cursor = end
    return (
      <span key={start}>
        {before}
        <mark>{text.slice(start, end)}</mark>
      </span>
    )
  })
  return (
    <>
      {sections}
      {text.slice(cursor)}
    </>
  )
}

function originalLink(value: string | null) {
  if (!value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:'
      ? url.href
      : null
  } catch {
    return null
  }
}

function ReviewCard({ review }: { review: IssueReview }) {
  const url = originalLink(review.url)
  return (
    <li className="evidence-card">
      {(review.rating !== null || review.date !== null) && (
        <div className="evidence-card__meta">
          {review.rating !== null && (
            <span
              className="review-rating"
              aria-label={`Оценка ${review.rating} из 5`}
            >
              <Star aria-hidden="true" size={14} /> {review.rating} / 5
            </span>
          )}
          {review.date !== null && (
            <time dateTime={review.date}>{formatDate(review.date)}</time>
          )}
        </div>
      )}
      <blockquote>
        <EvidenceText text={review.text} evidence={review.evidence} />
      </blockquote>
      {url && (
        <a href={url} target="_blank" rel="noopener noreferrer">
          Открыть оригинал <ArrowUpRight aria-hidden="true" size={15} />
        </a>
      )}
    </li>
  )
}

export function IssueDrawer({
  analysisId,
  issue,
  onClose,
  onReset,
}: {
  analysisId: string
  issue: Issue
  onClose: () => void
  onReset: () => void
}) {
  const drawer = useRef<HTMLDialogElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const titleId = useId()
  const details = useQuery({
    queryKey: ['issue', analysisId, issue.id],
    queryFn: ({ signal }) => api.getIssueDetails(analysisId, issue.id, signal),
    staleTime: Infinity,
    refetchOnMount: 'always',
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })

  useLayoutEffect(() => {
    const dialog = drawer.current
    if (!dialog) return
    const trigger = document.activeElement
    dialog.showModal()
    closeButton.current?.focus()
    return () => {
      if (dialog.open) dialog.close()
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus()
    }
  }, [])

  const snapshot =
    details.isFetching || details.error ? issue : (details.data ?? issue)
  const missingAnalysis =
    details.error instanceof ApiRequestError &&
    details.error.code === 'ANALYSIS_NOT_FOUND'
  const missingIssue =
    details.error instanceof ApiRequestError &&
    details.error.code === 'ISSUE_NOT_FOUND'

  return (
    <dialog
      className="issue-drawer"
      ref={drawer}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="issue-drawer__inner">
        <div className="issue-drawer__top">
          <h2 id={titleId}>{snapshot.title}</h2>
          <button
            ref={closeButton}
            type="button"
            className="issue-drawer__close"
            aria-label="Закрыть карточку"
            onClick={onClose}
          >
            <X aria-hidden="true" size={21} />
          </button>
        </div>
        <div className="issue-drawer__priority">
          <PriorityBadge priority={snapshot.priority} />
          <span>Приоритет по распространённости</span>
        </div>
        <dl className="issue-metrics">
          <div>
            <dt>Отзывов</dt>
            <dd>{formatInteger(snapshot.review_count)}</dd>
          </div>
          <div>
            <dt>Доля от всех</dt>
            <dd>{formatShare(snapshot.review_share)}</dd>
          </div>
          <div>
            <dt>Средняя оценка</dt>
            <dd>
              {snapshot.average_rating === null ? (
                <span aria-label="Нет оценок">—</span>
              ) : (
                formatRating(snapshot.average_rating)
              )}
            </dd>
          </div>
        </dl>
        <section className="issue-drawer__description">
          <h3>Описание</h3>
          <p>{snapshot.description}</p>
        </section>

        <section className="issue-drawer__reviews">
          <h3>Подтверждающие отзывы</h3>
          {details.isFetching || details.isPending ? (
            <p className="evidence-status" role="status">
              <LoaderCircle aria-hidden="true" className="spinner" size={18} />{' '}
              Загружаем оригиналы отзывов…
            </p>
          ) : details.error ? (
            <ErrorNotice error={details.error}>
              {missingAnalysis ? (
                <Button variant="ghost" onClick={onReset}>
                  Загрузить данные заново
                </Button>
              ) : missingIssue ? (
                <Button variant="ghost" onClick={onClose}>
                  Вернуться к проблемам
                </Button>
              ) : (
                <Button
                  variant="ghost"
                  disabled={details.isFetching}
                  onClick={() => void details.refetch({ cancelRefetch: false })}
                >
                  <RotateCw aria-hidden="true" size={15} /> Повторить загрузку
                  отзывов
                </Button>
              )}
            </ErrorNotice>
          ) : details.data?.reviews?.length ? (
            <ul className="evidence-list">
              {details.data.reviews.map((review) => (
                <ReviewCard key={review.id} review={review} />
              ))}
            </ul>
          ) : (
            <p className="evidence-status">Подтверждающих отзывов нет.</p>
          )}
        </section>
      </div>
    </dialog>
  )
}
