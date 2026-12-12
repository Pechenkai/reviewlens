import type { Issue, IssuePriority } from '../../api/types'

export type IssueOrder = 'priority' | 'count' | 'share' | 'rating'
export type PriorityFilter = IssuePriority | 'all'

export interface IssueFilters {
  search: string
  priority: PriorityFilter
  order: IssueOrder
}

export const defaultIssueFilters: IssueFilters = {
  search: '',
  priority: 'all',
  order: 'priority',
}

const priorityRank: Record<IssuePriority, number> = {
  high: 0,
  medium: 1,
  low: 2,
}

export function compareByCount(a: Issue, b: Issue) {
  return b.review_count - a.review_count || a.id.localeCompare(b.id)
}

function compareByPriority(a: Issue, b: Issue) {
  return (
    priorityRank[a.priority] - priorityRank[b.priority] || compareByCount(a, b)
  )
}

function compareByRating(a: Issue, b: Issue) {
  if (a.average_rating === null) return b.average_rating === null ? 0 : 1
  if (b.average_rating === null) return -1
  return a.average_rating - b.average_rating
}

const ordering: Record<IssueOrder, (a: Issue, b: Issue) => number> = {
  priority: compareByPriority,
  count: compareByCount,
  share: (a, b) => b.review_share - a.review_share || compareByCount(a, b),
  rating: (a, b) => compareByRating(a, b) || compareByPriority(a, b),
}

export function visibleIssues(
  issues: Issue[],
  { search, priority, order }: IssueFilters,
) {
  const match = search.trim().normalize('NFC').toLocaleLowerCase('ru-RU')
  return issues
    .filter(
      (issue) =>
        (priority === 'all' || issue.priority === priority) &&
        issue.title.normalize('NFC').toLocaleLowerCase('ru-RU').includes(match),
    )
    .sort(ordering[order])
}
