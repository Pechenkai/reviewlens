import { ArrowRight, LoaderCircle, RotateCw, Sparkles } from 'lucide-react'
import { ApiRequestError } from '../api/errors'
import { Button, ErrorNotice } from './ui'

export interface StartAnalysisProps {
  startError: Error | null
  isStarting: boolean
  isCoolingDown: boolean
  onStart: () => void
  onReset: () => void
}

export function StartAnalysisAction({
  startError,
  isStarting,
  isCoolingDown,
  onStart,
  onReset,
  retry = false,
}: StartAnalysisProps & { retry?: boolean }) {
  if (
    startError instanceof ApiRequestError &&
    startError.code === 'DATASET_NOT_FOUND'
  ) {
    return (
      <>
        <ErrorNotice error={startError} />
        <Button onClick={onReset}>Загрузить данные заново</Button>
      </>
    )
  }

  return (
    <>
      {startError && (
        <ErrorNotice error={startError}>
          {isCoolingDown && <span>Повтор станет доступен после паузы.</span>}
        </ErrorNotice>
      )}
      <Button disabled={isStarting || isCoolingDown} onClick={onStart}>
        {isStarting ? (
          <LoaderCircle aria-hidden="true" size={17} className="spinner" />
        ) : retry ? (
          <RotateCw aria-hidden="true" size={17} />
        ) : (
          <Sparkles aria-hidden="true" size={17} />
        )}
        {isStarting
          ? 'Запускаем анализ…'
          : retry
            ? 'Повторить анализ'
            : startError
              ? 'Повторить запуск'
              : 'Запустить анализ'}
        {!retry && !isStarting && (
          <ArrowRight aria-hidden="true" className="button-end" size={16} />
        )}
      </Button>
    </>
  )
}
