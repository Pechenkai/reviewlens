import { parse } from 'csv-parse/browser/esm/sync'
import { ApiRequestError } from '../api/errors'
import type { Review } from '../api/types'

export async function readReviewsCsv(file: File): Promise<Review[]> {
  if (!file.name.toLowerCase().endsWith('.csv')) {
    throw new ApiRequestError(
      'INVALID_FILE_TYPE',
      'Выберите файл с расширением .csv.',
      422,
    )
  }
  if (file.size > 5_000_000) {
    throw new ApiRequestError(
      'FILE_TOO_LARGE',
      'Размер файла превышает 5 МБ.',
      413,
    )
  }

  const bytes = await file.arrayBuffer()
  let records: string[][]
  try {
    const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes)
    records = parse(text, {
      record_delimiter: ['\r\n', '\n', '\r'],
      relax_column_count: true,
      skip_empty_lines: true,
    })
  } catch {
    throw new ApiRequestError(
      'INVALID_CSV',
      'Проверьте синтаксис файла, запятые-разделители и кодировку UTF-8.',
      400,
    )
  }

  const [header, ...rows] = records
  if (
    !header ||
    !header.includes('text') ||
    header.some((name) => !name.trim()) ||
    new Set(header).size !== header.length
  ) {
    throw new ApiRequestError(
      'INVALID_CSV',
      'Нужна колонка text и непустые уникальные названия колонок.',
      400,
    )
  }
  if (!rows.length) {
    throw new ApiRequestError('EMPTY_DATASET', 'В файле нет отзывов.', 422)
  }
  if (rows.length > 1000) {
    throw new ApiRequestError(
      'TOO_MANY_REVIEWS',
      'Файл содержит более 1000 отзывов.',
      413,
    )
  }

  const textColumn = header.indexOf('text')
  const ratingColumn = header.indexOf('rating')
  const dateColumn = header.indexOf('date')
  const urlColumn = header.indexOf('url')

  return rows.map((row, index) => {
    const text = row[textColumn]
    const rating = row[ratingColumn] || null
    const date = row[dateColumn] || null
    const url = row[urlColumn] || null

    function invalid(reason: string): never {
      throw new ApiRequestError(
        'INVALID_CSV',
        `Запись отзыва №${index + 1}. ${reason}`,
        422,
      )
    }

    if (row.length !== header.length)
      invalid('Число полей не совпадает с заголовком.')
    if (!text.trim()) invalid('Текст отзыва пуст.')
    if (rating !== null && !/^[1-5]$/.test(rating))
      invalid('Оценка должна быть целой от 1 до 5.')
    if (date !== null && !isCalendarDate(date))
      invalid('Укажите дату в формате ГГГГ-ММ-ДД.')
    if (url !== null && !isHttpUrl(url))
      invalid('Укажите абсолютную ссылку HTTP или HTTPS.')

    return {
      id: `review_${index + 1}`,
      text,
      rating: rating === null ? null : Number(rating),
      date,
      url,
    }
  })
}

function isCalendarDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith('0000-'))
    return false
  const date = new Date(`${value}T00:00:00Z`)
  return (
    Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value
  )
}

function isHttpUrl(value: string) {
  if (!/^https?:\/\/[^/\s\\]/i.test(value) || /\s/.test(value)) return false
  try {
    return Boolean(new URL(value).hostname)
  } catch {
    return false
  }
}
