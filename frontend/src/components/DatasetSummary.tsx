import { FileSpreadsheet } from 'lucide-react'
import type { ReactNode } from 'react'
import type { Dataset } from '../api/types'
import { formatInteger, formatRating } from '../lib/format'

export function DatasetSummary({
  dataset,
  children,
}: {
  dataset: Dataset
  children?: ReactNode
}) {
  return (
    <aside className="panel dataset-panel" aria-labelledby="dataset-title">
      <h2 id="dataset-title">Набор данных</h2>
      <div className="dataset-file">
        <span className="panel-icon">
          <FileSpreadsheet aria-hidden="true" size={18} />
        </span>
        <span className="dataset-file__name">{dataset.filename}</span>
      </div>
      <dl className="dataset-metrics">
        <div>
          <dt>Всего отзывов</dt>
          <dd>{formatInteger(dataset.total_reviews)}</dd>
        </div>
        {dataset.average_rating !== null && (
          <div>
            <dt>Средняя оценка</dt>
            <dd>
              {formatRating(dataset.average_rating)}
              <span> / 5</span>
            </dd>
          </div>
        )}
      </dl>
      {children && <div className="dataset-actions">{children}</div>}
    </aside>
  )
}
