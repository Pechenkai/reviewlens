import {
  ChartNoAxesColumnIncreasing,
  Check,
  ChevronRight,
  Plus,
} from 'lucide-react'
import { Fragment, useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { useMockApi } from '../api/config'
import type { WorkflowPage } from '../hooks/useReviewWorkflow'
import { Button } from './ui'

const steps = [
  { id: 'upload', label: 'Загрузка данных' },
  { id: 'preview', label: 'Предпросмотр' },
  { id: 'analysis', label: 'Анализ и результаты' },
] as const

const titles = {
  upload: 'Анализ отзывов',
  preview: 'Предпросмотр отзывов',
  analysis: 'Анализ отзывов',
} satisfies Record<WorkflowPage, string>

interface WorkflowLayoutProps {
  page: WorkflowPage
  hasDataset: boolean
  hasAnalysis: boolean
  busy: boolean
  onNavigate: (page: WorkflowPage) => void
  onReset: () => void
  children: ReactNode
}

export function WorkflowLayout({
  page,
  hasDataset,
  hasAnalysis,
  busy,
  onNavigate,
  onReset,
  children,
}: WorkflowLayoutProps) {
  const currentStep = steps.findIndex(({ id }) => id === page)
  const heading = useRef<HTMLHeadingElement>(null)
  const previousPage = useRef(page)

  useEffect(() => {
    if (previousPage.current !== page) heading.current?.focus()
    previousPage.current = page
  }, [page])

  return (
    <>
      <header className="app-header">
        <div className="app-header__inner">
          <div className="brand">
            <span className="brand__mark">
              <ChartNoAxesColumnIncreasing
                aria-hidden="true"
                size={20}
                strokeWidth={2.5}
              />
            </span>
            ReviewLens
          </div>
          <div className="header-actions">
            {useMockApi && (
              <span
                className="mode-label"
                title="Режим разработки, данные имитированы"
              >
                <span aria-hidden="true" className="mode-label__dot" />
                Демо-режим
                <span className="sr-only">, данные имитированы</span>
              </span>
            )}
            {hasDataset && (
              <Button
                variant="secondary"
                className="header-reset"
                disabled={busy}
                onClick={onReset}
              >
                <Plus aria-hidden="true" size={17} />
                Новый анализ
              </Button>
            )}
          </div>
        </div>
      </header>

      <main className="workspace">
        <div className="workflow-intro">
          <h1 ref={heading} tabIndex={-1}>
            {titles[page]}
          </h1>
          {page === 'upload' && (
            <p>
              Выявляйте повторяющиеся проблемы приложения по отзывам
              пользователей.
            </p>
          )}
          {page === 'preview' && (
            <p>Проверьте, как прочитались отзывы, и запустите анализ.</p>
          )}
        </div>

        <nav className="workflow-nav" aria-label="Этапы работы">
          <ol>
            {steps.map(({ id, label }, index) => {
              const current = page === id
              const available =
                id === 'upload' ||
                (id === 'preview' && hasDataset) ||
                (id === 'analysis' && hasAnalysis)
              const done = index < currentStep
              const content = (
                <>
                  <span className="workflow-step__number" aria-hidden="true">
                    {done ? <Check size={16} strokeWidth={2.6} /> : index + 1}
                  </span>
                  <span>{label}</span>
                </>
              )

              return (
                <Fragment key={id}>
                  {index > 0 && (
                    <li className="workflow-nav__separator" aria-hidden="true">
                      <ChevronRight size={17} />
                    </li>
                  )}
                  <li className="workflow-nav__item">
                    {available && !current ? (
                      <button
                        type="button"
                        className="workflow-step workflow-step--link"
                        disabled={busy}
                        onClick={() => onNavigate(id)}
                      >
                        {content}
                      </button>
                    ) : (
                      <span
                        className="workflow-step"
                        aria-current={current ? 'step' : undefined}
                      >
                        {content}
                      </span>
                    )}
                  </li>
                </Fragment>
              )
            })}
          </ol>
        </nav>

        {children}
      </main>
    </>
  )
}
