import { useRef } from 'react'
import {
  Bar,
  BarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { Issue } from '../../api/types'
import { formatInteger, formatReviewCount, formatShare } from '../../lib/format'
import { compareByCount } from './issue-order'

const rowHeight = 34

export function IssueChart({
  issues,
  onOpenIssue,
}: {
  issues: Issue[]
  onOpenIssue: (issue: Issue) => void
}) {
  const labels = useRef<HTMLOListElement>(null)
  const top = [...issues].sort(compareByCount).slice(0, 5)
  if (top.length === 0) return null

  return (
    <section className="panel issue-chart" aria-labelledby="issue-chart-title">
      <h3 id="issue-chart-title">Распространённость проблем</h3>
      <p className="panel-description">
        Проблемы с наибольшим числом затронутых отзывов.
      </p>

      <div className="issue-chart__grid">
        <ol className="issue-chart__rows" ref={labels}>
          {top.map((issue) => (
            <li key={issue.id} style={{ height: rowHeight }}>
              <button
                type="button"
                title={issue.title}
                aria-label={`Открыть проблему «${issue.title}» на диаграмме, ${formatReviewCount(issue.review_count)}, ${formatShare(issue.review_share)}`}
                onClick={() => onOpenIssue(issue)}
              >
                <span>{issue.title}</span>
              </button>
            </li>
          ))}
        </ol>
        <div
          className="issue-chart__bars"
          aria-hidden="true"
          style={{ height: top.length * rowHeight }}
        >
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={top}
              layout="vertical"
              margin={{ top: 0, right: 0, bottom: 0, left: 0 }}
              accessibilityLayer={false}
            >
              <XAxis type="number" domain={[0, top[0].review_count]} hide />
              <YAxis type="category" dataKey="id" hide />
              <Tooltip
                cursor={false}
                isAnimationActive={false}
                content={({ active, label }) => {
                  const issue = active
                    ? top.find(({ id }) => id === label)
                    : undefined
                  return (
                    issue && (
                      <div className="issue-chart__tooltip">
                        <strong>{issue.title}</strong>
                        <span>
                          {formatReviewCount(issue.review_count)} ·{' '}
                          {formatShare(issue.review_share)}
                        </span>
                      </div>
                    )
                  )
                }}
              />
              <Bar
                dataKey="review_count"
                fill="var(--color-accent)"
                background={{ fill: '#f0effa', radius: 5 }}
                radius={5}
                barSize={13}
                isAnimationActive={false}
                onClick={(_, index) => {
                  const issue = top[index]
                  if (issue) {
                    labels.current?.children[index]
                      ?.querySelector('button')
                      ?.focus({ preventScroll: true })
                    onOpenIssue(issue)
                  }
                }}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
        <ol className="issue-chart__counts" aria-hidden="true">
          {top.map((issue) => (
            <li key={issue.id} style={{ height: rowHeight }}>
              {formatInteger(issue.review_count)}
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}
