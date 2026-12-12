// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from '../src/App'
import { api } from '../src/api'
import { ApiRequestError } from '../src/api/errors'
import type { AnalysisCreateResponse, AnalysisResult } from '../src/api/types'
import dataset from '../../docs/examples/dataset_upload_response.json'
import demoWithoutRatings from '../../docs/examples/empty_dataset_upload_response.json'

vi.mock('../src/api', () => ({
  api: {
    uploadReviews: vi.fn(),
    loadDemoReviews: vi.fn(),
    createAnalysis: vi.fn(),
    getAnalysis: vi.fn(),
  },
}))

const transport = vi.mocked(api)
const accepted = { analysis_id: 'analysis_001', status: 'pending' } as const
const pending = {
  ...accepted,
  stage: null,
  progress: null,
  summary: null,
  issues: [],
} satisfies AnalysisResult
const completed = {
  analysis_id: accepted.analysis_id,
  status: 'completed',
  stage: null,
  progress: 100,
  summary: {
    total_reviews: 5,
    negative_reviews: 2,
    reviews_with_issues: 3,
    average_rating: 3,
    total_issues: 1,
    duration_seconds: 6,
  },
  issues: [
    {
      id: 'issue_001',
      title: 'Ошибки при входе',
      description: 'Пользователи сообщают, что не могут войти в аккаунт.',
      review_count: 3,
      review_share: 0.6,
      average_rating: 2.67,
      priority: 'high',
    },
  ],
} satisfies AnalysisResult

function button(name: string) {
  return screen.getByRole<HTMLButtonElement>('button', { name })
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((resolvePromise) => {
    resolve = resolvePromise
  })
  return { promise, resolve }
}

async function tick(ms = 20) {
  await act(async () => vi.advanceTimersByTimeAsync(ms))
}

async function startFromDemo() {
  render(<App />)
  fireEvent.click(button('Попробовать на демо-данных'))
  await tick()
  fireEvent.click(button('Запустить анализ'))
  await tick()
}

beforeEach(() => {
  vi.resetAllMocks()
  transport.loadDemoReviews.mockResolvedValue(dataset)
  transport.createAnalysis.mockResolvedValue(accepted)
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

it('validates file type and size before upload and reports a backend validation error', async () => {
  render(<App />)
  const input = screen.getByLabelText('CSV-файл')

  fireEvent.change(input, { target: { files: [] } })
  expect(screen.getByRole('alert').textContent).toBe(
    'Выберите CSV-файл с отзывами.',
  )
  fireEvent.change(input, {
    target: { files: [new File(['data'], 'reviews.txt')] },
  })
  expect(screen.getByRole('alert').textContent).toBe(
    'Выберите файл с расширением .csv.',
  )
  fireEvent.change(input, {
    target: { files: [new File([new Uint8Array(5_000_001)], 'reviews.csv')] },
  })
  expect(screen.getByRole('alert').textContent).toBe(
    'Размер файла превышает 5 МБ.',
  )
  expect(transport.uploadReviews).not.toHaveBeenCalled()

  const file = new File(['rating\n3'], 'REVIEWS.CSV')
  transport.uploadReviews.mockRejectedValueOnce(
    new ApiRequestError(
      'INVALID_CSV',
      'CSV-файл не содержит обязательную колонку text.',
      400,
    ),
  )
  fireEvent.change(input, { target: { files: [file] } })
  expect(
    await screen.findByText('CSV-файл не содержит обязательную колонку text.'),
  ).toBeTruthy()
  expect(transport.uploadReviews).toHaveBeenCalledWith(file)
})

it('imports one dropped file, shows the preview, and keeps it available after a failed replacement', async () => {
  const user = userEvent.setup()
  const file = new File(['text\nХорошо'], 'review.csv')
  transport.uploadReviews.mockResolvedValueOnce(dataset)
  render(<App />)

  const zone = screen.getByText('Перетащите CSV-файл сюда').parentElement!
  fireEvent.drop(zone, { dataTransfer: { files: [file, file] } })
  expect(screen.getByRole('alert').textContent).toBe(
    'Добавьте один CSV-файл за раз.',
  )
  expect(transport.uploadReviews).not.toHaveBeenCalled()
  fireEvent.drop(zone, { dataTransfer: { files: [file] } })

  const table = await screen.findByRole('table', {
    name: 'Предпросмотр отзывов',
  })
  expect(within(table).getAllByRole('row')).toHaveLength(6)
  expect(within(table).getByText('01.12.2026')).toBeTruthy()
  expect(within(table).getAllByLabelText('Оценка не указана')).toHaveLength(1)
  expect(screen.getByText(dataset.filename)).toBeTruthy()
  expect(screen.getByText('3,0')).toBeTruthy()

  const replacement = new File(['rating\n3'], 'replacement.csv')
  transport.uploadReviews.mockRejectedValueOnce(
    new ApiRequestError('INVALID_CSV', 'Проверьте заголовок.', 400),
  )
  const input = screen.getByLabelText<HTMLInputElement>('CSV-файл')
  const openPicker = vi.spyOn(input, 'click')
  await user.click(button('Заменить файл'))
  expect(openPicker).toHaveBeenCalledOnce()
  await user.upload(input, replacement)
  expect(await screen.findByRole('alert')).toBeTruthy()
  expect(transport.uploadReviews).toHaveBeenLastCalledWith(replacement)
  await user.click(button('Предпросмотр'))
  expect(await screen.findByText(dataset.filename)).toBeTruthy()
  expect(button('Запустить анализ').disabled).toBe(false)
})

it('shows demo loading, prevents duplicate uploads and keeps absent ratings out of the summary', async () => {
  const user = userEvent.setup()
  const response = deferred<typeof demoWithoutRatings>()
  transport.loadDemoReviews.mockReturnValueOnce(response.promise)
  render(<App />)

  await user.click(button('Попробовать на демо-данных'))
  expect(await screen.findByText('Загружаем демо-данные…')).toBeTruthy()
  expect(button('Выбрать файл').disabled).toBe(true)
  expect(button('Попробовать на демо-данных').disabled).toBe(true)
  expect(transport.loadDemoReviews).toHaveBeenCalledTimes(1)

  response.resolve(demoWithoutRatings)
  expect(await screen.findByText(demoWithoutRatings.filename)).toBeTruthy()
  expect(screen.queryByText('Средняя оценка')).toBeNull()
})

it('starts once, polls backend stages and stops with a rendered report', async () => {
  vi.useFakeTimers()
  const response = deferred<AnalysisCreateResponse>()
  transport.createAnalysis.mockReturnValueOnce(response.promise)
  transport.getAnalysis
    .mockResolvedValueOnce(pending)
    .mockResolvedValueOnce({
      ...pending,
      status: 'processing',
      stage: 'clustering',
    })
    .mockResolvedValueOnce(completed)
  render(<App />)

  fireEvent.click(button('Попробовать на демо-данных'))
  await tick()
  const start = button('Запустить анализ')
  fireEvent.click(start)
  fireEvent.click(start)
  await tick()
  expect(button('Запускаем анализ…').disabled).toBe(true)
  expect(transport.createAnalysis).toHaveBeenCalledTimes(1)
  expect(transport.createAnalysis).toHaveBeenCalledWith({
    dataset_id: dataset.dataset_id,
  })

  response.resolve(accepted)
  await tick()
  expect(
    screen.getByRole('heading', { name: 'Анализ ожидает запуска' }),
  ).toBeTruthy()
  expect(screen.getByRole('progressbar').hasAttribute('value')).toBe(false)
  expect(transport.getAnalysis).toHaveBeenCalledTimes(1)

  await tick(2_000)
  expect(
    screen.getByRole('heading', { name: 'Анализ выполняется' }),
  ).toBeTruthy()
  expect(
    screen.getByText('Группировка похожих жалоб').getAttribute('aria-current'),
  ).toBe('step')
  expect(transport.getAnalysis).toHaveBeenCalledTimes(2)

  await tick(2_000)
  expect(screen.getByRole('heading', { name: 'Анализ завершён' })).toBeTruthy()
  expect(
    screen.getByRole('rowheader', { name: 'Ошибки при входе' }),
  ).toBeTruthy()
  expect(screen.getByRole('cell', { name: /^60\s%$/ })).toBeTruthy()
  await tick(8_000)
  expect(transport.getAnalysis).toHaveBeenCalledTimes(3)
})

it('reads the result even when the start API reports an existing completed analysis', async () => {
  vi.useFakeTimers()
  transport.createAnalysis.mockResolvedValueOnce({
    ...accepted,
    status: 'completed',
  })
  transport.getAnalysis.mockResolvedValueOnce({
    ...completed,
    issues: [],
    summary: { ...completed.summary, reviews_with_issues: 0, total_issues: 0 },
  })

  await startFromDemo()
  expect(screen.getByText('В отзывах не найдено проблем.')).toBeTruthy()
  expect(transport.getAnalysis).toHaveBeenCalledWith(
    accepted.analysis_id,
    expect.any(AbortSignal),
  )
  await tick(5_000)
  expect(transport.getAnalysis).toHaveBeenCalledTimes(1)
})

it('cancels a request when leaving analysis and returns to the same analysis without a new POST', async () => {
  vi.useFakeTimers()
  const signals: AbortSignal[] = []
  transport.getAnalysis
    .mockImplementationOnce((_, signal) => {
      if (signal) signals.push(signal)
      return new Promise((_, reject) => {
        signal?.addEventListener('abort', () => reject(signal.reason), {
          once: true,
        })
      })
    })
    .mockResolvedValueOnce(completed)

  await startFromDemo()
  fireEvent.click(button('Предпросмотр'))
  await tick(5_000)
  expect(signals[0].aborted).toBe(true)
  expect(transport.getAnalysis).toHaveBeenCalledTimes(1)
  expect(
    screen.getByRole('heading', { name: 'Предпросмотр отзывов' }),
  ).toBeTruthy()

  fireEvent.click(button('К анализу'))
  await tick()
  expect(screen.getByRole('heading', { name: 'Анализ завершён' })).toBeTruthy()
  expect(transport.getAnalysis).toHaveBeenLastCalledWith(
    accepted.analysis_id,
    expect.any(AbortSignal),
  )
  expect(transport.createAnalysis).toHaveBeenCalledTimes(1)
})

it('stops polling at a terminal failure and launches a fresh analysis on explicit retry', async () => {
  vi.useFakeTimers()
  transport.getAnalysis
    .mockResolvedValueOnce({
      ...pending,
      status: 'failed',
      error: { code: 'ANALYSIS_TIMEOUT', message: 'Превышено время анализа.' },
    })
    .mockResolvedValueOnce({ ...completed, analysis_id: 'analysis_002' })
  transport.createAnalysis
    .mockResolvedValueOnce(accepted)
    .mockResolvedValueOnce({ ...accepted, analysis_id: 'analysis_002' })

  await startFromDemo()
  expect(screen.getByRole('alert').textContent).toBe('Превышено время анализа.')
  await tick(6_000)
  expect(transport.getAnalysis).toHaveBeenCalledTimes(1)
  fireEvent.click(button('Повторить анализ'))
  await tick()

  expect(screen.getByRole('heading', { name: 'Анализ завершён' })).toBeTruthy()
  expect(transport.getAnalysis).toHaveBeenLastCalledWith(
    'analysis_002',
    expect.any(AbortSignal),
  )
  expect(transport.createAnalysis).toHaveBeenCalledTimes(2)
})

it('retries status with the same ID and offers a new upload after ANALYSIS_NOT_FOUND', async () => {
  vi.useFakeTimers()
  transport.getAnalysis
    .mockRejectedValueOnce(
      new ApiRequestError('NETWORK_ERROR', 'Сервер недоступен.'),
    )
    .mockRejectedValueOnce(
      new ApiRequestError(
        'ANALYSIS_NOT_FOUND',
        'Запись анализа не найдена.',
        404,
      ),
    )

  await startFromDemo()
  expect(screen.getByRole('alert').textContent).toBe('Сервер недоступен.')
  await tick(6_000)
  expect(transport.getAnalysis).toHaveBeenCalledTimes(1)
  fireEvent.click(button('Проверить статус ещё раз'))
  await tick()
  expect(transport.getAnalysis).toHaveBeenLastCalledWith(
    accepted.analysis_id,
    expect.any(AbortSignal),
  )
  expect(transport.createAnalysis).toHaveBeenCalledTimes(1)
  expect(screen.getByRole('heading', { name: 'Анализ не найден' })).toBeTruthy()

  fireEvent.click(button('Загрузить данные заново'))
  expect(screen.getByRole('heading', { name: 'Загрузите отзывы' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Предпросмотр' })).toBeNull()
})

it('respects Retry-After before enabling another start attempt', async () => {
  vi.useFakeTimers()
  transport.createAnalysis.mockRejectedValueOnce(
    new ApiRequestError(
      'ANALYSIS_BUSY',
      'Другой анализ ещё выполняется.',
      429,
      2,
    ),
  )

  await startFromDemo()
  expect(screen.getByRole('alert').textContent).toBe(
    'Другой анализ ещё выполняется.',
  )
  expect(button('Повторить запуск').disabled).toBe(true)
  await tick(2_000)
  expect(button('Повторить запуск').disabled).toBe(false)
  expect(transport.createAnalysis).toHaveBeenCalledTimes(1)
})

it('retries a failed upload from the same source after the backend becomes reachable', async () => {
  const user = userEvent.setup()
  const file = new File(['text\nХорошо'], 'reviews.csv')
  transport.uploadReviews
    .mockRejectedValueOnce(
      new ApiRequestError('NETWORK_ERROR', 'Сервер недоступен.'),
    )
    .mockResolvedValueOnce(dataset)
  render(<App />)
  await user.upload(screen.getByLabelText<HTMLInputElement>('CSV-файл'), file)
  expect((await screen.findByRole('alert')).textContent).toBe(
    'Сервер недоступен.',
  )
  await user.click(button('Повторить загрузку'))

  expect(
    await screen.findByRole('table', { name: 'Предпросмотр отзывов' }),
  ).toBeTruthy()
  expect(transport.uploadReviews.mock.calls).toEqual([[file], [file]])
})

it('recovers from a rejected analysis start and keeps the accepted dataset', async () => {
  vi.useFakeTimers()
  transport.createAnalysis
    .mockRejectedValueOnce(
      new ApiRequestError(
        'LLM_UNAVAILABLE',
        'Анализатор временно недоступен.',
        503,
      ),
    )
    .mockResolvedValueOnce(accepted)
  transport.getAnalysis.mockResolvedValueOnce(completed)

  await startFromDemo()
  expect(screen.getByRole('alert').textContent).toBe(
    'Анализатор временно недоступен.',
  )
  expect(transport.getAnalysis).not.toHaveBeenCalled()
  fireEvent.click(button('Повторить запуск'))
  await tick()

  expect(screen.getByRole('heading', { name: 'Анализ завершён' })).toBeTruthy()
  expect(transport.createAnalysis.mock.calls).toEqual([
    [{ dataset_id: dataset.dataset_id }],
    [{ dataset_id: dataset.dataset_id }],
  ])
})

it('revalidates a completed report on return and stops after the server loses it', async () => {
  vi.useFakeTimers()
  transport.getAnalysis
    .mockResolvedValueOnce(completed)
    .mockRejectedValueOnce(
      new ApiRequestError('ANALYSIS_NOT_FOUND', 'Анализ не найден.', 404),
    )
  await startFromDemo()
  expect(screen.getByRole('heading', { name: 'Анализ завершён' })).toBeTruthy()
  await tick(8_000)
  expect(transport.getAnalysis).toHaveBeenCalledTimes(1)

  fireEvent.click(button('Предпросмотр'))
  fireEvent.click(button('К анализу'))
  await tick()
  expect(screen.getByRole('heading', { name: 'Анализ не найден' })).toBeTruthy()
  expect(
    screen.queryByRole('rowheader', { name: 'Ошибки при входе' }),
  ).toBeNull()
  await tick(8_000)
  expect(transport.getAnalysis).toHaveBeenCalledTimes(2)
})
