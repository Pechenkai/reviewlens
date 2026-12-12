// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeAll, expect, it, vi } from 'vitest'
import data from '../../docs/examples/analysis_completed_response.json'
import authIssue from '../../docs/examples/issue_details_response.json'
import { api } from '../src/api'
import { ApiRequestError } from '../src/api/errors'
import type { AnalysisResult, IssueDetails } from '../src/api/types'
import { AnalysisResults } from '../src/components/AnalysisResults'

vi.mock('../src/api', () => ({ api: { getIssueDetails: vi.fn() } }))

const getIssueDetails = vi.mocked(api.getIssueDetails)
const result = {
  ...data,
  status: 'completed',
  stage: null,
  progress: 100,
  issues: [
    { ...data.issues[0], priority: 'high' },
    { ...data.issues[1], priority: 'medium' },
    { ...data.issues[2], priority: 'low' },
  ],
} satisfies Extract<AnalysisResult, { status: 'completed' }>
const authDetails = { ...authIssue, priority: 'high' } satisfies IssueDetails

beforeAll(() => {
  // jsdom exposes the element but does not implement its modal methods.
  if (!HTMLDialogElement.prototype.showModal) {
    Object.defineProperties(HTMLDialogElement.prototype, {
      showModal: {
        value(this: HTMLDialogElement) {
          this.open = true
        },
      },
      close: {
        value(this: HTMLDialogElement) {
          this.open = false
        },
      },
    })
  }
})

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

function show(
  completed: Extract<AnalysisResult, { status: 'completed' }> = result,
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  const onReset = vi.fn()
  render(
    <QueryClientProvider client={client}>
      <AnalysisResults
        result={completed}
        filename="reviews.csv"
        onReset={onReset}
      />
    </QueryClientProvider>,
  )
  return { onReset }
}

it('uses summary fields for metrics and orders issues by priority then count without changing data', () => {
  const extra = {
    ...result.issues[0],
    id: 'issue_004',
    title: 'Вторая проблема высокого приоритета',
    review_count: 2,
  }
  const issues = [result.issues[2], extra, result.issues[1], result.issues[0]]
  show({
    ...result,
    summary: { ...result.summary, negative_reviews: 2, reviews_with_issues: 4 },
    issues,
  })

  const table = within(screen.getByRole('table'))
  expect(
    table.getAllByRole('rowheader').map((header) => header.textContent),
  ).toEqual([
    result.issues[0].title,
    extra.title,
    result.issues[1].title,
    result.issues[2].title,
  ])
  expect(issues[0].id).toBe(result.issues[2].id)
  expect(table.getAllByText('Высокий')).toHaveLength(2)
  expect(table.getByText('Средний')).toBeTruthy()
  expect(table.getByText('Низкий')).toBeTruthy()
  expect(table.getByLabelText('Нет оценок')).toBeTruthy()

  const metric = screen.getByText('Отзывов с проблемами').parentElement
  expect(metric?.querySelector('dd')?.textContent).toBe('4')
  expect(
    screen.getByText('Средняя оценка').parentElement?.querySelector('dd')
      ?.textContent,
  ).toBe('3,0 / 5')
  expect(
    screen
      .getByText('Время анализа')
      .parentElement?.querySelector('dd')
      ?.textContent?.replace(/\s/g, ' '),
  ).toBe('12,4 с')
})

it('shows missing ratings without inventing a value and renders an empty result', () => {
  show({
    ...result,
    issues: [],
    summary: {
      ...result.summary,
      total_issues: 0,
      average_rating: null,
      reviews_with_issues: 0,
      duration_seconds: 0,
    },
  })
  expect(screen.getByText('В отзывах не найдено проблем.')).toBeTruthy()
  expect(screen.getByLabelText('Нет оценок').textContent).toBe('—')
  expect(
    screen
      .getByText('Время анализа')
      .parentElement?.querySelector('dd')
      ?.textContent?.replace(/\s/g, ' '),
  ).toBe('0 с')
  expect(screen.queryByRole('table')).toBeNull()
})

it('opens issue details, preserves original text and returns focus to the issue after closing', async () => {
  const user = userEvent.setup()
  let resolve!: (details: IssueDetails) => void
  getIssueDetails.mockImplementationOnce(
    () =>
      new Promise((complete) => {
        resolve = complete
      }),
  )
  show()
  const action = screen.getByRole('button', {
    name: 'Открыть проблему «Ошибки при входе»',
  })
  await user.click(action)

  const drawer = within(
    screen.getByRole('dialog', { name: 'Ошибки при входе' }),
  )
  expect(drawer.getByRole('status').textContent).toContain(
    'Загружаем оригиналы отзывов',
  )
  resolve(authDetails)
  await drawer.findByRole('link', { name: 'Открыть оригинал' })
  const link = drawer.getByRole('link', { name: 'Открыть оригинал' })
  expect(link.getAttribute('href')).toBe(authDetails.reviews[1].url)
  expect(link.getAttribute('rel')).toBe('noopener noreferrer')
  expect(getIssueDetails).toHaveBeenCalledWith(
    result.analysis_id,
    authDetails.id,
    expect.any(AbortSignal),
  )
  const originals = drawer.getAllByRole('blockquote')
  expect(originals.map((quote) => quote.textContent)).toEqual(
    authDetails.reviews.map((review) => review.text),
  )
  expect(originals[0].querySelector('mark')?.textContent).toBe(
    authDetails.reviews[0].evidence[0],
  )
  expect(drawer.getByText('01.12.2026')).toBeTruthy()
  expect(drawer.getByLabelText('Оценка 1 из 5')).toBeTruthy()

  await user.click(drawer.getByRole('button', { name: 'Закрыть карточку' }))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(document.activeElement).toBe(action)
})

it('cancels the detail request when the drawer closes', async () => {
  let signal: AbortSignal | undefined
  getIssueDetails.mockImplementationOnce((_, __, requestSignal) => {
    signal = requestSignal
    return new Promise((_, reject) =>
      signal?.addEventListener('abort', () => reject(signal?.reason), {
        once: true,
      }),
    )
  })
  show()
  fireEvent.click(screen.getByRole('rowheader', { name: 'Ошибки при входе' }))
  const drawer = screen.getByRole('dialog')
  fireEvent(drawer, new Event('cancel', { cancelable: true }))

  expect(signal?.aborted).toBe(true)
  expect(screen.queryByRole('dialog')).toBeNull()
})

it('retries a transient error for the same issue and handles a missing review list', async () => {
  const user = userEvent.setup()
  getIssueDetails
    .mockRejectedValueOnce(
      new ApiRequestError('NETWORK_ERROR', 'Сервер недоступен.'),
    )
    .mockResolvedValueOnce({ ...authDetails, reviews: [] })
  show()
  await user.click(
    screen.getByRole('button', { name: 'Открыть проблему «Ошибки при входе»' }),
  )

  expect((await screen.findByRole('alert')).textContent).toBe(
    'Сервер недоступен.',
  )
  await user.click(
    screen.getByRole('button', { name: 'Повторить загрузку отзывов' }),
  )
  expect(await screen.findByText('Подтверждающих отзывов нет.')).toBeTruthy()
  expect(getIssueDetails).toHaveBeenCalledTimes(2)
  expect(getIssueDetails).toHaveBeenLastCalledWith(
    result.analysis_id,
    authDetails.id,
    expect.any(AbortSignal),
  )
})

it('offers a new dataset after the backend loses the analysis', async () => {
  const user = userEvent.setup()
  getIssueDetails.mockRejectedValueOnce(
    new ApiRequestError('ANALYSIS_NOT_FOUND', 'Анализ не найден.', 404),
  )
  const { onReset } = show()
  await user.click(
    screen.getByRole('button', { name: 'Открыть проблему «Ошибки при входе»' }),
  )
  await user.click(
    await screen.findByRole('button', { name: 'Загрузить данные заново' }),
  )
  expect(onReset).toHaveBeenCalledOnce()
})

it('omits absent review metadata and skips links outside HTTP(S)', async () => {
  getIssueDetails.mockResolvedValueOnce({
    ...authDetails,
    reviews: [
      {
        ...authDetails.reviews[0],
        rating: null,
        date: null,
        url: 'javascript:example()',
      },
    ],
  })
  show()
  await userEvent.click(
    screen.getByRole('button', { name: 'Открыть проблему «Ошибки при входе»' }),
  )
  const drawer = within(screen.getByRole('dialog'))

  expect((await drawer.findByRole('blockquote')).textContent).toBe(
    authDetails.reviews[0].text,
  )
  expect(drawer.queryByRole('link')).toBeNull()
  expect(drawer.queryByLabelText(/Оценка \d из 5/)).toBeNull()
  expect(drawer.queryByText('01.12.2026')).toBeNull()
})

it('combines case-insensitive search, priority and sorting, then resets the controls', async () => {
  const user = userEvent.setup()
  show()
  const labels = () =>
    within(screen.getByRole('table'))
      .getAllByRole('rowheader')
      .map((header) => header.textContent)
  const search = screen.getByRole('searchbox', { name: 'Поиск по названию' })
  const priority = screen.getByRole('combobox', { name: 'Приоритет' })
  const sorting = screen.getByRole('combobox', { name: 'Сортировка' })
  const reset = screen.getByRole('button', { name: 'Сбросить фильтры' })

  await user.selectOptions(sorting, 'rating')
  expect(labels()).toEqual([
    result.issues[1].title,
    result.issues[0].title,
    result.issues[2].title,
  ])
  await user.selectOptions(sorting, 'count')
  expect(labels()).toEqual(result.issues.map(({ title }) => title))
  await user.selectOptions(sorting, 'share')
  expect(labels()).toEqual(result.issues.map(({ title }) => title))

  await user.type(search, ' ВХОДЕ ')
  expect(labels()).toEqual([result.issues[0].title])
  await user.selectOptions(priority, 'medium')
  expect(screen.getByText('Проблемы не найдены.')).toBeTruthy()
  expect(screen.queryByRole('table')).toBeNull()

  await user.click(reset)
  expect(labels()).toEqual(result.issues.map(({ title }) => title))
  expect(
    screen.getByRole<HTMLButtonElement>('button', { name: 'Сбросить фильтры' })
      .disabled,
  ).toBe(true)
})

it('uses the same issues, counts and order in both views, including more than five groups', async () => {
  const user = userEvent.setup()
  const extraIssues = Array.from({ length: 5 }, (_, index) => ({
    ...result.issues[2],
    id: 'extra-' + index,
    title: 'Проблема ' + index,
  }))
  const issues = [...extraIssues, ...result.issues]
  getIssueDetails.mockResolvedValue(authDetails)
  show({ ...result, issues })

  const chartName = 'Распространённость проблем'
  const chart = within(await screen.findByRole('region', { name: chartName }))
  function expectSameOrder() {
    const tableRows = within(screen.getByRole('table'))
      .getAllByRole('row')
      .slice(1)
    expect(
      chart.getAllByRole('button').map((button) => button.textContent),
    ).toEqual(
      tableRows.map((row) => within(row).getByRole('rowheader').textContent),
    )
    expect(
      [
        ...chart
          .getByRole('list')
          .parentElement!.querySelectorAll('.issue-chart__counts li'),
      ].map((item) => item.textContent),
    ).toEqual(
      tableRows.map((row) => within(row).getAllByRole('cell')[0].textContent),
    )
  }
  expect(chart.getAllByRole('button')).toHaveLength(8)
  expectSameOrder()
  const sort = screen.getByRole('combobox', { name: 'Сортировка' })
  for (const order of ['count', 'share', 'rating']) {
    await user.selectOptions(sort, order)
    expectSameOrder()
  }
  await user.selectOptions(
    screen.getByRole('combobox', { name: 'Приоритет' }),
    'high',
  )
  expectSameOrder()
  const chartButton = chart.getByRole('button', { name: /Ошибки при входе/ })
  await user.click(chartButton)
  await within(screen.getByRole('dialog')).findAllByRole('blockquote')
  await user.click(screen.getByRole('button', { name: 'Закрыть карточку' }))
  await user.click(
    screen.getByRole('button', { name: 'Открыть проблему «Ошибки при входе»' }),
  )
  await within(screen.getByRole('dialog')).findAllByRole('blockquote')
  expect(getIssueDetails).toHaveBeenCalledTimes(2)
  expect(getIssueDetails).toHaveBeenLastCalledWith(
    result.analysis_id,
    authDetails.id,
    expect.any(AbortSignal),
  )
  await user.click(screen.getByRole('button', { name: 'Закрыть карточку' }))
  await user.type(screen.getByRole('searchbox'), 'нет совпадений')
  expect(screen.queryByRole('region', { name: chartName })).toBeNull()
  expect(screen.queryByRole('table')).toBeNull()
})

it.each(['ANALYSIS_NOT_FOUND', 'ISSUE_NOT_FOUND'])(
  'revalidates cached originals when reopened and hides them after %s',
  async (code) => {
    const user = userEvent.setup()
    let reject!: (error: Error) => void
    getIssueDetails.mockResolvedValueOnce(authDetails).mockImplementationOnce(
      () =>
        new Promise((_resolve, fail) => {
          reject = fail
        }),
    )
    const { onReset } = show()
    const open = screen.getByRole('button', {
      name: 'Открыть проблему «Ошибки при входе»',
    })
    await user.click(open)
    await within(screen.getByRole('dialog')).findAllByRole('blockquote')
    await user.click(screen.getByRole('button', { name: 'Закрыть карточку' }))

    await user.click(open)
    expect(getIssueDetails).toHaveBeenCalledTimes(2)
    const drawer = within(screen.getByRole('dialog'))
    expect(drawer.getByText('Загружаем оригиналы отзывов…')).toBeTruthy()
    expect(drawer.queryByRole('blockquote')).toBeNull()

    reject(new ApiRequestError(code, 'Запись больше недоступна.', 404))
    expect(await drawer.findByRole('alert')).toBeTruthy()
    expect(drawer.queryByRole('blockquote')).toBeNull()
    if (code === 'ANALYSIS_NOT_FOUND') {
      await user.click(
        drawer.getByRole('button', { name: 'Загрузить данные заново' }),
      )
      expect(onReset).toHaveBeenCalledOnce()
    } else {
      await user.click(
        drawer.getByRole('button', { name: 'Вернуться к проблемам' }),
      )
      expect(screen.queryByRole('dialog')).toBeNull()
    }
  },
)

it('preserves long multiline text with overlapping and separate evidence', async () => {
  const text =
    'Пояснение к отзыву. '.repeat(80) +
    '\nВход не работает, экран входа зависает.\nПуш пришёл поздно.'
  getIssueDetails.mockResolvedValueOnce({
    ...authDetails,
    reviews: [
      {
        ...authDetails.reviews[0],
        text,
        evidence: [
          'Вход не работает, экран входа',
          'экран входа зависает.',
          'Пуш пришёл поздно.',
        ],
      },
    ],
  })
  show()
  await userEvent.click(
    screen.getByRole('button', { name: 'Открыть проблему «Ошибки при входе»' }),
  )
  const quote = await within(screen.getByRole('dialog')).findByRole(
    'blockquote',
  )
  expect(quote.textContent).toBe(text)
  expect(
    [...quote.querySelectorAll('mark')].map((span) => span.textContent),
  ).toEqual(['Вход не работает, экран входа зависает.', 'Пуш пришёл поздно.'])
})
