import { ArrowRight, RefreshCw, Star } from 'lucide-react'
import type { DatasetUploadResponse } from '../api/types'
import { formatDate, formatInteger } from '../lib/format'
import { DatasetSummary } from './DatasetSummary'
import { StartAnalysisAction } from './StartAnalysisAction'
import type { StartAnalysisProps } from './StartAnalysisAction'
import { Button } from './ui'

interface PreviewPanelProps extends StartAnalysisProps {
  dataset: DatasetUploadResponse
  hasAnalysis: boolean
  onReplace: () => void
  onShowAnalysis: () => void
}

export function PreviewPanel({
  dataset,
  hasAnalysis,
  onReplace,
  onShowAnalysis,
  ...start
}: PreviewPanelProps) {
  return (
    <div className="work-grid">
      <section className="panel preview-panel" aria-labelledby="preview-title">
        <div className="preview-panel__header">
          <div>
            <h2 id="preview-title">Отзывы из файла</h2>
            <p className="panel-description">
              Показано {formatInteger(dataset.preview.length)} из{' '}
              {formatInteger(dataset.total_reviews)}
            </p>
          </div>
          <Button
            variant="secondary"
            disabled={start.isStarting}
            onClick={onReplace}
          >
            <RefreshCw aria-hidden="true" size={16} />
            Заменить файл
          </Button>
        </div>

        <div className="table-scroll">
          <table className="review-table" aria-label="Предпросмотр отзывов">
            <thead>
              <tr>
                <th scope="col">Дата</th>
                <th scope="col">Оценка</th>
                <th scope="col">Отзыв</th>
              </tr>
            </thead>
            <tbody>
              {dataset.preview.map((review) => (
                <tr key={review.id}>
                  <td>
                    {review.date ? (
                      <time dateTime={review.date}>
                        {formatDate(review.date)}
                      </time>
                    ) : (
                      <span aria-label="Дата не указана">—</span>
                    )}
                  </td>
                  <td>
                    {review.rating === null ? (
                      <span aria-label="Оценка не указана">—</span>
                    ) : (
                      <span className="review-rating">
                        <Star aria-hidden="true" size={14} />
                        {review.rating}
                      </span>
                    )}
                  </td>
                  <td className="review-text">{review.text}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <DatasetSummary dataset={dataset}>
        {hasAnalysis ? (
          <Button onClick={onShowAnalysis}>
            К анализу <ArrowRight aria-hidden="true" size={16} />
          </Button>
        ) : (
          <StartAnalysisAction {...start} />
        )}
      </DatasetSummary>
    </div>
  )
}
