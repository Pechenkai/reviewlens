import { ArrowUpRight, ListChecks } from 'lucide-react'
import type { Issue, IssuePriority } from '../../api/types'
import { formatInteger, formatRating, formatShare } from '../../lib/format'
import { PriorityBadge } from './PriorityBadge'

const priorityRank: Record<IssuePriority, number> = {
  high: 0,
  medium: 1,
  low: 2,
}

export function IssueTable({
  issues,
  onOpenIssue,
}: {
  issues: Issue[]
  onOpenIssue: (issue: Issue) => void
}) {
  const orderedIssues = [...issues].sort(
    (a, b) =>
      priorityRank[a.priority] - priorityRank[b.priority] ||
      b.review_count - a.review_count,
  )

  return (
    <section className="panel issue-table-panel" aria-labelledby="issues-title">
      <div className="issue-table-header">
        <h3 id="issues-title">Выявленные проблемы</h3>
        {issues.length > 0 && (
          <p className="panel-description">
            Приоритет отражает распространённость проблемы среди всех отзывов.
          </p>
        )}
      </div>

      {orderedIssues.length ? (
        <div className="table-scroll">
          <table className="issue-table" aria-labelledby="issues-title">
            <thead>
              <tr>
                <th scope="col">Проблема</th>
                <th scope="col">Отзывов</th>
                <th scope="col">Доля</th>
                <th scope="col">Оценка</th>
                <th scope="col">Приоритет</th>
                <th scope="col">
                  <span className="sr-only">Действие</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {orderedIssues.map((issue) => (
                <tr
                  key={issue.id}
                  onClick={(event) => {
                    event.currentTarget.querySelector('button')?.focus()
                    onOpenIssue(issue)
                  }}
                >
                  <th scope="row">{issue.title}</th>
                  <td>{formatInteger(issue.review_count)}</td>
                  <td>{formatShare(issue.review_share)}</td>
                  <td>
                    {issue.average_rating === null ? (
                      <span aria-label="Нет оценок">—</span>
                    ) : (
                      formatRating(issue.average_rating)
                    )}
                  </td>
                  <td>
                    <PriorityBadge priority={issue.priority} />
                  </td>
                  <td>
                    <button
                      className="issue-table__open"
                      type="button"
                      aria-label={`Открыть проблему «${issue.title}»`}
                      onClick={(event) => {
                        event.stopPropagation()
                        onOpenIssue(issue)
                      }}
                    >
                      <ArrowUpRight aria-hidden="true" size={18} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="results-empty">
          <span className="panel-icon">
            <ListChecks aria-hidden="true" size={19} />
          </span>
          <div>
            <p>В отзывах не найдено проблем.</p>
            <span>
              Можно вернуться к предпросмотру или проанализировать другой набор.
            </span>
          </div>
        </div>
      )}
    </section>
  )
}
