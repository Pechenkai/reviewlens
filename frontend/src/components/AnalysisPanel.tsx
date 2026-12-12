import {
  Check,
  CircleAlert,
  LoaderCircle,
  RotateCw,
  Sparkles,
} from 'lucide-react'
import type {
  AnalysisCreateResponse,
  AnalysisStage,
  Dataset,
} from '../api/types'
import { ApiRequestError } from '../api/errors'
import { useAnalysisStatus } from '../hooks/useAnalysisStatus'
import { AnalysisResults } from './AnalysisResults'
import { DatasetSummary } from './DatasetSummary'
import { StartAnalysisAction } from './StartAnalysisAction'
import type { StartAnalysisProps } from './StartAnalysisAction'
import { Button, ErrorNotice } from './ui'

const stages: { id: AnalysisStage; title: string }[] = [
  { id: 'preprocessing', title: 'Подготовка данных' },
  { id: 'extraction', title: 'Извлечение проблем из отзывов' },
  { id: 'clustering', title: 'Группировка похожих жалоб' },
  { id: 'aggregation', title: 'Формирование отчёта' },
]

interface AnalysisPanelProps extends StartAnalysisProps {
  dataset: Dataset
  analysis: AnalysisCreateResponse
}

export function AnalysisPanel({
  dataset,
  analysis,
  ...start
}: AnalysisPanelProps) {
  const statusQuery = useAnalysisStatus(
    dataset.dataset_id,
    analysis.analysis_id,
  )
  const result =
    statusQuery.data?.status === 'completed' && statusQuery.isFetching
      ? undefined
      : statusQuery.data
  const showDashboard = result?.status === 'completed' && !statusQuery.error
  let content

  if (statusQuery.error) {
    const missing =
      statusQuery.error instanceof ApiRequestError &&
      statusQuery.error.code === 'ANALYSIS_NOT_FOUND'
    content = (
      <section
        className="panel analysis-panel"
        aria-labelledby="analysis-error-title"
      >
        <div className="analysis-heading">
          <span className="analysis-symbol analysis-symbol--error">
            <CircleAlert aria-hidden="true" size={25} />
          </span>
          <h2 id="analysis-error-title">
            {missing ? 'Анализ не найден' : 'Не удалось получить статус'}
          </h2>
        </div>
        <ErrorNotice error={statusQuery.error} />
        <div className="analysis-actions">
          {missing ? (
            <Button onClick={start.onReset}>Загрузить данные заново</Button>
          ) : (
            <Button
              onClick={() => void statusQuery.refetch({ cancelRefetch: false })}
              disabled={statusQuery.isFetching}
            >
              {statusQuery.isFetching ? (
                <LoaderCircle
                  aria-hidden="true"
                  className="spinner"
                  size={17}
                />
              ) : (
                <RotateCw aria-hidden="true" size={17} />
              )}
              {statusQuery.isFetching
                ? 'Проверяем статус…'
                : 'Проверить статус ещё раз'}
            </Button>
          )}
        </div>
      </section>
    )
  } else if (result?.status === 'completed') {
    content = (
      <AnalysisResults
        key={result.analysis_id}
        result={result}
        filename={dataset.filename}
        onReset={start.onReset}
      />
    )
  } else if (result?.status === 'failed') {
    content = (
      <section
        className="panel analysis-panel"
        aria-labelledby="analysis-failed-title"
      >
        <div className="analysis-heading">
          <span className="analysis-symbol analysis-symbol--error">
            <CircleAlert aria-hidden="true" size={25} />
          </span>
          <h2 id="analysis-failed-title">Не удалось завершить анализ</h2>
        </div>
        <ErrorNotice error={result.error.message} />
        <div className="analysis-actions">
          <StartAnalysisAction {...start} retry />
        </div>
      </section>
    )
  } else {
    const stage = result?.status === 'processing' ? result.stage : null
    const progress = result?.status === 'processing' ? result.progress : null
    const activeStep = stages.findIndex(({ id }) => id === stage)
    const status = result?.status ?? statusQuery.data?.status ?? analysis.status
    const title =
      status === 'completed'
        ? 'Загружаем результаты'
        : status === 'processing'
          ? 'Анализ выполняется'
          : 'Анализ ожидает запуска'

    content = (
      <section
        className="panel analysis-panel"
        aria-labelledby="analysis-progress-title"
      >
        <div className="analysis-heading">
          <span className="analysis-symbol">
            <Sparkles aria-hidden="true" size={25} />
          </span>
          <div role="status">
            <h2 id="analysis-progress-title">{title}</h2>
            {activeStep >= 0 ? (
              <span className="sr-only">
                Текущий этап. {stages[activeStep].title}
              </span>
            ) : (
              <p className="panel-description">
                Обновляем статус автоматически.
              </p>
            )}
          </div>
        </div>
        <div className="analysis-progress">
          <div
            className={`analysis-progress__bar${progress === null ? ' analysis-progress__bar--indeterminate' : ''}`}
          >
            <progress
              aria-label="Готовность анализа"
              max={100}
              value={progress ?? undefined}
            />
          </div>
          {progress !== null && <span>{progress}%</span>}
        </div>
        {status !== 'completed' && (
          <ol className="analysis-stages" aria-label="Этапы анализа">
            {stages.map(({ id, title: label }, index) => (
              <li
                key={id}
                aria-current={index === activeStep ? 'step' : undefined}
              >
                <span className="analysis-stages__marker" aria-hidden="true">
                  {index < activeStep ? <Check size={14} /> : index + 1}
                </span>
                {label}
              </li>
            ))}
          </ol>
        )}
      </section>
    )
  }

  return (
    <div className={showDashboard ? undefined : 'work-grid'}>
      {content}
      <span className="sr-only" role="status">
        {result?.status === 'completed'
          ? 'Анализ завершён. Результаты готовы.'
          : ''}
      </span>
      {!showDashboard && <DatasetSummary dataset={dataset} />}
    </div>
  )
}
