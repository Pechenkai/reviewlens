import { CheckCircle2 } from 'lucide-react'
import type { AnalysisResult, IssuePriority } from '../api/types'
import { formatInteger, formatReviewCount, formatShare } from '../lib/format'

const priorityLabels: Record<IssuePriority, string> = {
  high: 'Высокий',
  medium: 'Средний',
  low: 'Низкий',
}

export function AnalysisResults({
  result,
}: {
  result: Extract<AnalysisResult, { status: 'completed' }>
}) {
  return (
    <section className="panel result-panel" aria-labelledby="result-title">
      <div className="analysis-heading">
        <span className="analysis-symbol analysis-symbol--success">
          <CheckCircle2 aria-hidden="true" size={27} />
        </span>
        <div>
          <h2 id="result-title">Анализ завершён</h2>
          <p className="panel-description">
            Проверено {formatReviewCount(result.summary.total_reviews)}.
          </p>
        </div>
      </div>

      <dl className="result-metrics">
        <div>
          <dt>Выявлено проблем</dt>
          <dd>{formatInteger(result.summary.total_issues)}</dd>
        </div>
        <div>
          <dt>Отзывов с проблемами</dt>
          <dd>{formatInteger(result.summary.reviews_with_issues)}</dd>
        </div>
      </dl>

      {result.issues.length ? (
        <div className="result-issues">
          <h3>Выявленные проблемы</h3>
          <ul className="issue-list">
            {result.issues.map((issue) => (
              <li className="issue-list__item" key={issue.id}>
                <div className="issue-list__heading">
                  <h4>{issue.title}</h4>
                  <span
                    className={`priority priority--${issue.priority}`}
                    title="Приоритет по распространённости"
                  >
                    <span className="sr-only">
                      Приоритет по распространённости.{' '}
                    </span>
                    {priorityLabels[issue.priority]}
                  </span>
                </div>
                <p>{issue.description}</p>
                <div className="issue-list__count">
                  {formatReviewCount(issue.review_count)} ·{' '}
                  {formatShare(issue.review_share)}
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <p className="empty-report">В отзывах не найдено проблем.</p>
      )}
    </section>
  )
}
