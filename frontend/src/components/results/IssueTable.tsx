import { ArrowUpRight, ListChecks, Search } from 'lucide-react'
import { useId } from 'react'
import type { Issue } from '../../api/types'
import { formatInteger, formatRating, formatShare } from '../../lib/format'
import { Button } from '../ui'
import { PriorityBadge, priorityLabels } from './PriorityBadge'
import { defaultIssueFilters } from './issue-order'
import type { IssueFilters, IssueOrder, PriorityFilter } from './issue-order'

export function IssueTable({
  issues,
  totalIssues,
  filters,
  onFilterChange,
  onOpenIssue,
}: {
  issues: Issue[]
  totalIssues: number
  filters: IssueFilters
  onFilterChange: (filters: IssueFilters) => void
  onOpenIssue: (issue: Issue) => void
}) {
  const priorityId = useId()
  const orderId = useId()
  const { search, priority, order } = filters
  const isFiltered =
    search.length > 0 || priority !== 'all' || order !== 'priority'

  return (
    <section className="panel issue-table-panel" aria-labelledby="issues-title">
      <div className="issue-table-header">
        <h3 id="issues-title">Выявленные проблемы</h3>
        {totalIssues > 0 && (
          <p className="panel-description">
            Приоритет отражает распространённость проблемы среди всех отзывов.
          </p>
        )}
      </div>

      {totalIssues > 0 && (
        <div className="issue-filters">
          <label className="issue-filter">
            <span>Поиск по названию</span>
            <span className="issue-filter__search">
              <Search size={16} aria-hidden="true" />
              <input
                type="search"
                value={search}
                onChange={(event) =>
                  onFilterChange({
                    ...filters,
                    search: event.currentTarget.value,
                  })
                }
              />
            </span>
          </label>
          <div className="issue-filter">
            <label htmlFor={priorityId}>Приоритет</label>
            <select
              id={priorityId}
              value={priority}
              onChange={(event) =>
                onFilterChange({
                  ...filters,
                  priority: event.currentTarget.value as PriorityFilter,
                })
              }
            >
              <option value="all">Все приоритеты</option>
              {Object.entries(priorityLabels).map(([id, label]) => (
                <option value={id} key={id}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="issue-filter">
            <label htmlFor={orderId}>Сортировка</label>
            <select
              id={orderId}
              value={order}
              onChange={(event) =>
                onFilterChange({
                  ...filters,
                  order: event.currentTarget.value as IssueOrder,
                })
              }
            >
              <option value="priority">По приоритету</option>
              <option value="count">По числу отзывов</option>
              <option value="share">По доле отзывов</option>
              <option value="rating">По оценке, сначала низкие</option>
            </select>
          </div>
          <Button
            variant="ghost"
            disabled={!isFiltered}
            onClick={() => onFilterChange(defaultIssueFilters)}
          >
            Сбросить фильтры
          </Button>
          <p className="issue-filter-count" role="status">
            Показано {formatInteger(issues.length)} из{' '}
            {formatInteger(totalIssues)}
          </p>
        </div>
      )}

      {issues.length ? (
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
              {issues.map((issue) => (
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
            <p>
              {totalIssues
                ? 'Проблемы не найдены.'
                : 'В отзывах не найдено проблем.'}
            </p>
            <span>
              {totalIssues
                ? 'Измените запрос или сбросьте фильтры.'
                : 'Можно вернуться к предпросмотру или проанализировать другой набор.'}
            </span>
          </div>
        </div>
      )}
    </section>
  )
}
