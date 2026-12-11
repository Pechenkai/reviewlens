const integer = new Intl.NumberFormat('ru-RU')
const rating = new Intl.NumberFormat('ru-RU', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
})
const percent = new Intl.NumberFormat('ru-RU', {
  style: 'percent',
  maximumFractionDigits: 1,
})
const duration = new Intl.NumberFormat('ru-RU', {
  style: 'unit',
  unit: 'second',
  unitDisplay: 'short',
  maximumFractionDigits: 1,
})
const date = new Intl.DateTimeFormat('ru-RU', {
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
  timeZone: 'UTC',
})
const plural = new Intl.PluralRules('ru-RU')

export const formatInteger = (value: number) => integer.format(value)
export const formatRating = (value: number) => rating.format(value)
export const formatShare = (value: number) => percent.format(value)
export const formatDuration = (value: number) => duration.format(value)
export const formatDate = (value: string) =>
  date.format(new Date(value + 'T00:00:00Z'))

export function formatReviewCount(value: number) {
  const form = plural.select(value)
  const noun = form === 'one' ? 'отзыв' : form === 'few' ? 'отзыва' : 'отзывов'
  return `${formatInteger(value)} ${noun}`
}
