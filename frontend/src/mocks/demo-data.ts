import uploadExample from '../../../docs/examples/dataset_upload_response.json'
import authExample from '../../../docs/examples/issue_details_response.json'
import notificationExample from '../../../docs/examples/second_issue_details_response.json'
import exportExample from '../../../docs/examples/singleton_issue_details_response.json'
import emptyExample from '../../../docs/examples/empty_dataset_upload_response.json'
import type { IssueDetails, IssueReview, Review } from '../api/types'

export interface DatasetContent {
  filename: string
  reviews: Review[]
  issues: IssueDetails[]
}

interface DemoGroup {
  title: string
  description: string
  count: number
  phrases: string[]
  seedReviews?: IssueReview[]
}

const groups: DemoGroup[] = [
  {
    title: authExample.title,
    description: authExample.description,
    count: 44,
    phrases: [
      'код из СМС не принимается',
      'после входа снова открывается форма пароля',
      'экран входа зависает после подтверждения',
    ],
    seedReviews: authExample.reviews,
  },
  {
    title: notificationExample.title,
    description: notificationExample.description,
    count: 37,
    phrases: [
      'уведомления о новых сообщениях приходят через час',
      'напоминание приходит после события',
      'уведомление видно только после открытия приложения',
    ],
    seedReviews: notificationExample.reviews,
  },
  {
    title: 'Вылеты при оплате',
    description:
      'Приложение закрывается во время оплаты картой или после подтверждения платежа.',
    count: 29,
    phrases: [
      'после подтверждения платежа приложение закрывается',
      'экран оплаты исчезает после ввода реквизитов',
      'при выборе карты приложение вылетает',
    ],
  },
  {
    title: 'Медленная загрузка каталога',
    description:
      'Пользователи долго ждут появления списка товаров и результатов поиска.',
    count: 25,
    phrases: [
      'список товаров долго не появляется',
      'результаты поиска загружаются почти минуту',
      'каталог долго показывает пустые карточки',
    ],
  },
  {
    title: 'Потеря черновиков',
    description:
      'Черновики пропадают после переключения на другой экран или возвращения в приложение.',
    count: 18,
    phrases: [
      'введённый текст исчезает после сворачивания',
      'черновик пропал при возврате на экран',
      'не сохраняется комментарий при смене вкладки',
    ],
  },
  {
    title: exportExample.title,
    description: exportExample.description,
    count: 16,
    phrases: [
      'после экспорта файл не появляется в загрузках',
      'экспорт останавливается без создания файла',
      'отчёт не скачивается после нажатия кнопки',
    ],
    seedReviews: exportExample.reviews,
  },
  {
    title: 'Сброс фильтров каталога',
    description: 'При возврате из карточки товара пропадают выбранные фильтры.',
    count: 10,
    phrases: [
      'при возврате в каталог исчезает фильтр по цене',
      'выбранный размер сбрасывается после просмотра товара',
      'фильтры каждый раз сбрасываются после открытия карточки',
    ],
  },
  {
    title: 'Неверная тема оформления',
    description: 'После перезапуска приложение иногда теряет выбранную тему.',
    count: 7,
    phrases: [
      'после перезапуска включается светлая тема',
      'тёмная тема не сохраняется',
      'оформление переключается на системное при запуске',
    ],
  },
]

const contexts = [
  'На Android',
  'После обновления',
  'При работе через мобильную сеть',
  'При обычном использовании',
  'После переустановки',
  'На iPhone',
]

const followUps = [
  'Повторил три раза, результат тот же.',
  'Заметил это на прошлой неделе.',
  'На другом телефоне получилось воспроизвести.',
  'Раньше такого не было.',
  'Перезапуск не помог.',
  'Пришлось открыть веб-версию.',
  'Остальные функции работают нормально.',
]

const positiveReviews = [
  'Каталог открывается быстро, нужный товар нашёл сразу.',
  'Спасибо за удобную оплату, всё прошло с первого раза.',
  'Уведомления приходят вовремя, стало удобнее следить за статусом.',
  'Легко вошла на новом телефоне. Приложение работает стабильно.',
  'Экспортировал отчёт за месяц, файл сразу появился в загрузках.',
  'Easy to find my previous orders and the interface feels responsive.',
  'Нейтральное впечатление, пока пользуюсь только каталогом.',
]

export function averageRating(reviews: Review[]): number | null {
  let total = 0
  let rated = 0
  for (const { rating } of reviews) {
    if (rating !== null) {
      total += rating
      rated++
    }
  }
  return rated === 0 ? null : total / rated
}

export function createDemoDataset(empty: boolean): DatasetContent {
  if (empty) {
    return {
      filename: emptyExample.filename,
      reviews: emptyExample.preview,
      issues: [],
    }
  }

  const reviews: Review[] = [...uploadExample.preview]
  const groupsWithReviews = groups.map((group, groupIndex) => {
    const related = [...(group.seedReviews ?? [])]
    for (let index = 0; index < group.count; index++) {
      const phrase = group.phrases[index % group.phrases.length]
      const context = contexts[(index + groupIndex) % contexts.length]
      const followUp =
        followUps[Math.floor(index / group.phrases.length) % followUps.length]
      const position = reviews.length + 1
      const review: Review = {
        id: `review_${String(position).padStart(3, '0')}`,
        text: `${context} ${phrase}. ${followUp}`,
        rating: position % 9 === 0 ? null : 1 + (position % 4),
        date: demoDate(position),
        url:
          position % 7 === 0 ? `https://example.com/reviews/${position}` : null,
      }

      reviews.push(review)
      related.push({ ...review, evidence: [phrase] })
    }
    return { group, related }
  })

  while (reviews.length < 240) {
    const position = reviews.length + 1
    reviews.push({
      id: `review_${String(position).padStart(3, '0')}`,
      text: positiveReviews[position % positiveReviews.length],
      rating: position % 9 === 0 ? null : 3 + (position % 3),
      date: demoDate(position),
      url: null,
    })
  }

  const issues = groupsWithReviews.map(
    ({ group, related }, index): IssueDetails => {
      const share = related.length / reviews.length
      return {
        id: `issue_${String(index + 1).padStart(3, '0')}`,
        title: group.title,
        description: group.description,
        review_count: related.length,
        review_share: share,
        average_rating: averageRating(related),
        priority: share >= 0.15 ? 'high' : share >= 0.05 ? 'medium' : 'low',
        reviews: related,
      }
    },
  )

  return { filename: 'reviewlens-demo.csv', reviews, issues }
}

function demoDate(position: number): string | null {
  if (position % 6 === 0) return null
  return `2026-12-${String(1 + (position % 10)).padStart(2, '0')}`
}
