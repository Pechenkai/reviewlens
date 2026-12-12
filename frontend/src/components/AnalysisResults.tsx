import {
  CheckCircle2,
  Clock3,
  FileText,
  ListFilter,
  MessageSquareWarning,
  Star,
} from 'lucide-react'
import { lazy, Suspense, useState } from 'react'
import type { AnalysisResult, Issue } from '../api/types'
import { formatDuration, formatInteger, formatRating } from '../lib/format'
import { IssueDrawer } from './results/IssueDrawer'
import { IssueTable } from './results/IssueTable'
import { defaultIssueFilters, visibleIssues } from './results/issue-order'
import './results/results.css'

function ChartStatus({ unavailable = false }: { unavailable?: boolean }) {
  return (
    <section className="panel issue-chart">
      <h3>Распространённость проблем</h3>
      <p className="panel-description" role="status">
        {unavailable
          ? 'Диаграмма недоступна. Данные можно посмотреть в таблице.'
          : 'Загружаем диаграмму…'}
      </p>
    </section>
  )
}

const IssueChart = lazy(() =>
  import('./results/IssueChart').then(
    ({ IssueChart }) => ({ default: IssueChart }),
    () => ({ default: () => <ChartStatus unavailable /> }),
  ),
)

type CompletedResult = Extract<AnalysisResult, { status: 'completed' }>

export function AnalysisResults({
  result,
  filename,
  onReset,
}: {
  result: CompletedResult
  filename: string
  onReset: () => void
}) {
  const [selectedIssue, setSelectedIssue] = useState<Issue | null>(null)
  const [filters, setFilters] = useState(defaultIssueFilters)
  const { summary, issues } = result
  const displayedIssues = visibleIssues(issues, filters)
  const metrics = [
    {
      label: 'Проанализировано отзывов',
      value: formatInteger(summary.total_reviews),
      icon: FileText,
    },
    {
      label: 'Средняя оценка',
      value:
        summary.average_rating === null
          ? null
          : formatRating(summary.average_rating),
      unit: '/ 5',
      icon: Star,
    },
    {
      label: 'Отзывов с проблемами',
      value: formatInteger(summary.reviews_with_issues),
      icon: MessageSquareWarning,
    },
    {
      label: 'Выявлено проблем',
      value: formatInteger(summary.total_issues),
      icon: ListFilter,
    },
    {
      label: 'Время анализа',
      value: formatDuration(summary.duration_seconds),
      icon: Clock3,
    },
  ]

  return (
    <section className="dashboard" aria-labelledby="result-title">
      <div className="dashboard-heading">
        <span className="analysis-symbol analysis-symbol--success">
          <CheckCircle2 aria-hidden="true" size={25} />
        </span>
        <div>
          <h2 id="result-title">Анализ завершён</h2>
          <p>
            Источник данных{' '}
            <span className="dashboard-heading__filename">{filename}</span>
          </p>
        </div>
      </div>

      <dl className="dashboard-metrics" aria-label="Сводка анализа">
        {metrics.map(({ label, value, unit, icon: Icon }) => (
          <div className="dashboard-metric" key={label}>
            <dt>
              <span className="panel-icon">
                <Icon aria-hidden="true" size={17} />
              </span>
              {label}
            </dt>
            <dd>
              {value === null ? (
                <span aria-label="Нет оценок">—</span>
              ) : (
                <>
                  {value}
                  {unit && (
                    <span className="dashboard-metric__unit"> {unit}</span>
                  )}
                </>
              )}
            </dd>
          </div>
        ))}
      </dl>

      {displayedIssues.length > 0 && (
        <Suspense fallback={<ChartStatus />}>
          <IssueChart issues={displayedIssues} onOpenIssue={setSelectedIssue} />
        </Suspense>
      )}
      <IssueTable
        issues={displayedIssues}
        totalIssues={issues.length}
        filters={filters}
        onFilterChange={setFilters}
        onOpenIssue={setSelectedIssue}
      />

      {selectedIssue && (
        <IssueDrawer
          key={selectedIssue.id}
          analysisId={result.analysis_id}
          issue={selectedIssue}
          onClose={() => setSelectedIssue(null)}
          onReset={onReset}
        />
      )}
    </section>
  )
}
