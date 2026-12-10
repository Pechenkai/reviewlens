import {
  ArrowDownToLine,
  ArrowRight,
  ClipboardList,
  Database,
  FileSpreadsheet,
  LoaderCircle,
  Upload,
} from 'lucide-react'
import { useRef, useState } from 'react'
import type { DragEvent } from 'react'
import { ApiRequestError } from '../api/errors'
import { Button, ErrorNotice } from './ui'

const optionalColumns = [
  { name: 'rating', meaning: 'Оценка от 1 до 5' },
  { name: 'date', meaning: 'Дата в формате ГГГГ-ММ-ДД' },
  { name: 'url', meaning: 'Ссылка на отзыв (HTTP или HTTPS)' },
  { name: 'id', meaning: 'Внешний идентификатор' },
]

interface UploadPanelProps {
  pending: 'file' | 'demo' | null
  error: string | Error | null
  onBrowse: () => void
  onFiles: (files: FileList) => void
  onDemo: () => void
  onRetry: () => void
}

export function UploadPanel({
  pending,
  error,
  onBrowse,
  onFiles,
  onDemo,
  onRetry,
}: UploadPanelProps) {
  const [dragging, setDragging] = useState(false)
  const dragDepth = useRef(0)
  const busy = pending !== null
  const canRetry =
    error instanceof ApiRequestError &&
    (error.code === 'NETWORK_ERROR' ||
      error.code === 'REQUEST_TIMEOUT' ||
      (error.status ?? 0) >= 500)

  function onDragEnter(event: DragEvent) {
    event.preventDefault()
    if (busy || !event.dataTransfer.types.includes('Files')) return
    dragDepth.current++
    setDragging(true)
  }

  function onDragLeave(event: DragEvent) {
    event.preventDefault()
    dragDepth.current = Math.max(0, dragDepth.current - 1)
    if (dragDepth.current === 0) setDragging(false)
  }

  function onDrop(event: DragEvent) {
    event.preventDefault()
    dragDepth.current = 0
    setDragging(false)
    if (!busy) onFiles(event.dataTransfer.files)
  }

  return (
    <div className="work-grid">
      <section className="panel upload-panel" aria-labelledby="upload-title">
        <h2 id="upload-title">Загрузите отзывы</h2>
        <p className="panel-description">
          Добавьте CSV-файл с отзывами о вашем приложении.
        </p>

        <div
          className={`drop-zone${dragging && !busy ? ' drop-zone--active' : ''}`}
          onDragEnter={onDragEnter}
          onDragLeave={onDragLeave}
          onDragOver={(event) => {
            event.preventDefault()
            event.dataTransfer.dropEffect = busy ? 'none' : 'copy'
          }}
          onDrop={onDrop}
        >
          <span className="drop-zone__icon">
            {pending === 'file' ? (
              <LoaderCircle aria-hidden="true" className="spinner" size={27} />
            ) : (
              <Upload aria-hidden="true" size={26} strokeWidth={1.8} />
            )}
          </span>
          <p className="drop-zone__title">Перетащите CSV-файл сюда</p>
          <Button onClick={onBrowse} disabled={busy}>
            <FileSpreadsheet aria-hidden="true" size={17} />
            Выбрать файл
          </Button>
          <p className="drop-zone__details">CSV · до 5 МБ · до 1 000 отзывов</p>
        </div>

        {pending && (
          <p className="upload-status" role="status">
            {pending === 'file' ? 'Загружаем файл…' : 'Загружаем демо-данные…'}
          </p>
        )}
        {error && (
          <ErrorNotice error={error}>
            {canRetry && (
              <Button variant="ghost" onClick={onRetry}>
                Повторить загрузку
              </Button>
            )}
          </ErrorNotice>
        )}

        <div className="demo-row">
          <span className="demo-row__icon">
            <Database aria-hidden="true" size={19} />
          </span>
          <div className="demo-row__text">
            <p>Нет файла под рукой?</p>
            <span>Откройте готовый набор отзывов.</span>
          </div>
          <Button variant="secondary" onClick={onDemo} disabled={busy}>
            Попробовать на демо-данных
            <ArrowRight aria-hidden="true" size={16} />
          </Button>
        </div>
      </section>

      <aside className="panel format-panel" aria-labelledby="format-title">
        <div className="panel-title-row">
          <span className="panel-icon">
            <ClipboardList aria-hidden="true" size={18} />
          </span>
          <h2 id="format-title">Формат CSV</h2>
        </div>
        <p className="panel-description">
          Кодировка UTF-8, разделитель — запятая.
        </p>
        <dl className="csv-columns">
          <div className="csv-columns__required">
            <dt>
              <code>text</code>
            </dt>
            <dd>Текст отзыва · обязательно</dd>
          </div>
          {optionalColumns.map(({ name, meaning }) => (
            <div key={name}>
              <dt>
                <code>{name}</code>
              </dt>
              <dd>{meaning}</dd>
            </div>
          ))}
        </dl>
        <a
          className="sample-link"
          href={import.meta.env.BASE_URL + 'reviewlens-sample.csv'}
          download
        >
          <ArrowDownToLine aria-hidden="true" size={17} />
          Скачать пример CSV
        </a>
      </aside>
    </div>
  )
}
