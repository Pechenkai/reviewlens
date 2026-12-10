import { useMockApi } from './api/config'

export default function App() {
  return (
    <main className="mx-auto max-w-5xl px-6 py-16">
      <p className="font-semibold text-blue-700">ReviewLens</p>
      <h1 className="mt-4 text-4xl font-semibold tracking-tight">
        Анализ отзывов
      </h1>
      <p className="mt-3 max-w-lg text-slate-600">
        Выявляйте проблемы мобильного приложения по отзывам пользователей.
      </p>
      {useMockApi && (
        <p className="mt-8 w-fit rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Режим разработки · данные имитированы
        </p>
      )}
    </main>
  )
}
