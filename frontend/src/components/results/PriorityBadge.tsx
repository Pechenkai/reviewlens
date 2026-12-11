import type { IssuePriority } from '../../api/types'

export const priorityLabels: Record<IssuePriority, string> = {
  high: 'Высокий',
  medium: 'Средний',
  low: 'Низкий',
}

export function PriorityBadge({ priority }: { priority: IssuePriority }) {
  return (
    <span
      className={`priority priority--${priority}`}
      title="Приоритет по распространённости"
    >
      {priorityLabels[priority]}
    </span>
  )
}
