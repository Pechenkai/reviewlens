import { CircleAlert } from 'lucide-react'
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { ApiRequestError } from '../api/errors'

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'ghost'
}

export function Button({
  variant = 'primary',
  className = '',
  ...props
}: ButtonProps) {
  return (
    <button
      type="button"
      className={`button button--${variant} ${className}`}
      {...props}
    />
  )
}

export function ErrorNotice({
  error,
  children,
}: {
  error: string | Error
  children?: ReactNode
}) {
  const message =
    typeof error === 'string'
      ? error
      : error instanceof ApiRequestError
        ? error.message
        : 'Не удалось выполнить запрос. Попробуйте ещё раз.'

  return (
    <div className="notice notice--error">
      <CircleAlert aria-hidden="true" size={19} />
      <div className="notice__content">
        <p role="alert">{message}</p>
        {children}
      </div>
    </div>
  )
}
